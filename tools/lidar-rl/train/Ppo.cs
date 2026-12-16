using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using TanksAI.Core;

internal static class Ppo
{
    private const int D = LidarActor.Dim, H = Program.Horizon, Episodes = 8, Batch = H*Episodes;
    private const int Mini = 256, Epochs = 4;
    private const float Gamma = .98f, Lambda = .95f, Clip = .2f, Entropy = .008f;

    internal sealed class Adam
    {
        private readonly float[] m, v;
        private int step;
        internal Adam(int dim) { m = new float[dim]; v = new float[dim]; }
        internal void Apply(float[] w, float[] gradient, float rate, int batch = Mini)
        {
            step++;
            float correction = rate*MathF.Sqrt(1-MathF.Pow(.999f,step))/(1-MathF.Pow(.9f,step));
            for (int i = 0; i < w.Length; i++)
            {
                float g = gradient[i] / batch;
                m[i] = .9f*m[i] + .1f*g; v[i] = .999f*v[i] + .001f*g*g;
                w[i] += correction*m[i]/(MathF.Sqrt(v[i])+1e-8f);
            }
            Array.Clear(gradient);
        }
    }
    private static void ValueFeatures(float[] x, int start, float[] y, int pos)
    {
        for (int j = 0; j < D; j++)
            y[pos+j] = .25f * (x[start+j] + x[start+D+j] + x[start+2*D+j] + x[start+3*D+j]);
        y[pos+D] = 1;
    }
    // Производная максимизируемой clipped-цели по каждому logit.
    internal static double Objective(ReadOnlySpan<float> p, int action, float oldP, float advantage, Span<float> dz)
    {
        float ratio = p[action] / oldP, clipped = Math.Clamp(ratio,1-Clip,1+Clip);
        float scalar = ((advantage > 0 && ratio > 1+Clip) || (advantage < 0 && ratio < 1-Clip)) ? 0 : ratio*advantage;
        double entropy = 0;
        for (int a = 0; a < 4; a++) entropy -= p[a] * Math.Log(Math.Max(1e-30f, p[a]));
        for (int a = 0; a < 4; a++)
            dz[a] = scalar*((action == a ? 1f : 0f)-p[a]) - Entropy*p[a]*((float)entropy+MathF.Log(Math.Max(1e-30f,p[a])));
        return Math.Min(ratio*advantage,clipped*advantage) + Entropy*entropy;
    }
    internal static float GradientCheck()
    {
        var rng = new RandomSource(109);
        float[] x = Enumerable.Range(0,4*D).Select(_=>rng.Uniform(-1,1)).ToArray();
        float[] w = Enumerable.Range(0,D).Select(_=>rng.Uniform(-.12f,.12f)).ToArray();
        float max = 0;
        Span<float> p = stackalloc float[4], dz = stackalloc float[4], scratch = stackalloc float[4];
        foreach (float adv in new[]{-.6f,1.1f})
        foreach (float scale in new[]{.65f,1f,1.45f})
        {
            LidarActor.Distribution(x,0,w,p);
            float reference = p[2]*scale;
            Objective(p,2,reference,adv,dz);
            for (int j = 0; j < D; j++)
            {
                float analytical = 0;
                for (int a = 0; a < 4; a++) analytical += dz[a]*x[a*D+j];
                const float h=.002f;
                float initial=w[j]; w[j]=initial+h; LidarActor.Distribution(x,0,w,p);
                double plus = Objective(p,2,reference,adv,scratch);
                w[j]=initial-h; LidarActor.Distribution(x,0,w,p);
                double minus = Objective(p,2,reference,adv,scratch);
                w[j]=initial;
                max=Math.Max(max,Math.Abs(analytical-(float)((plus-minus)/(2*h))));
            }
        }
        if (max > .0005f) throw new InvalidOperationException($"Ошибка численного градиента PPO: {max:G4}.");
        return max;
    }
    internal static float[] Train(ExperimentSettings s, int budget, int workers, List<object> history)
    {
        int vdim=D+1;
        var w = new float[D]; var critic = new float[vdim];
        var actor = new LidarActor(s,w);
        var actorAdam = new Adam(D); var criticAdam = new Adam(vdim);
        var grad = new float[D]; var vg = new float[vdim];
        var observations = new float[Batch*4*D]; var values = new float[Batch*vdim];
        var oldProb = new float[Batch]; var oldValue = new float[Batch]; var reward = new float[Batch];
        var actions = new int[Batch]; var advantages = new float[Batch]; var target = new float[Batch];
        var ends = new float[Episodes]; var captures = new int[Episodes];
        var shuffle = new RandomSource(s.Seed); var order = Enumerable.Range(0,Batch).ToArray();
        var parallel = new ParallelOptions{MaxDegreeOfParallelism=workers};
        Span<float> probabilities=stackalloc float[4], deriv=stackalloc float[4];
        for (int round = 0; round < budget/Batch; round++)
        {
            Array.Clear(captures);
            Parallel.For(0,Episodes,parallel,e=>
            {
                int envSeed=Program.EpisodeSeed(s.Seed,round,e);
                var env=new TankEnvironment(s,envSeed);
                var noise=new RandomSource(unchecked(envSeed*971+917));
                float[] obs = new float[32];
                Span<float> p=stackalloc float[4];
                for (int t=0; t<H; t++)
                {
                    int i=e*H+t, pos=i*4*D;
                    env.Observe(obs); actor.Encode(obs,observations,pos);
                    LidarActor.Distribution(observations,pos,w,p);
                    int a=LidarActor.Sample(p,noise); actions[i]=a; oldProb[i]=p[a];
                    ValueFeatures(observations,pos,values,i*vdim); oldValue[i]=LidarActor.Dot(values,i*vdim,critic);
                    var result=env.Step(a); reward[i]=result.Reward; captures[e]+=result.Captures;
                    if (result.Terminated) throw new InvalidOperationException("PPO требует непрерывный сбор целей.");
                }
                // При ограничении длины используем последнюю оценку той же физической сцены.
                float[] finalX = new float[4*D], finalV = new float[vdim];
                env.Observe(obs); actor.Encode(obs,finalX); ValueFeatures(finalX,0,finalV,0);
                ends[e] = LidarActor.Dot(finalV,0,critic);
            });
            for (int e=0; e<Episodes; e++)
            {
                float next=ends[e], gae=0;
                for (int t=H-1; t>=0; t--)
                {
                    int i=e*H+t;
                    gae=reward[i]+Gamma*next-oldValue[i]+Gamma*Lambda*gae;
                    advantages[i]=gae; next=oldValue[i]; target[i]=gae+next;
                }
            }
            float mean=advantages.Average(), std=MathF.Sqrt(advantages.Average(a=>(a-mean)*(a-mean))+1e-8f);
            for (int i=0;i<Batch;i++) advantages[i]=(advantages[i]-mean)/std;
            for (int epoch=0;epoch<Epochs;epoch++)
            {
                for (int k=Batch-1;k>0;k--) { int j=shuffle.Next(k+1); (order[k],order[j])=(order[j],order[k]); }
                for (int k=0;k<Batch;k++)
                {
                    int i=order[k], pos=i*4*D;
                    LidarActor.Distribution(observations,pos,w,probabilities);
                    Objective(probabilities,actions[i],oldProb[i],advantages[i],deriv);
                    for (int a=0;a<4;a++)
                        for (int j=0;j<D;j++) grad[j]+=deriv[a]*observations[pos+a*D+j];
                    float error=target[i]-LidarActor.Dot(values,i*vdim,critic);
                    for (int j=0;j<vdim;j++) vg[j]+=error*values[i*vdim+j];
                    if ((k+1)%Mini==0)
                    {
                        actorAdam.Apply(w,grad,.028f); criticAdam.Apply(critic,vg,.003f);
                    }
                }
            }
            history.Add(new { transitions=(round+1)*Batch, meanReturn=reward.Sum()/Episodes,
                capturesPer1000=1000.0*captures.Sum()/Batch });
        }
        return w;
    }
}
