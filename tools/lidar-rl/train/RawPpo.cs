using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using TanksAI.Core;

internal static class RawPpo
{
    private const int Episodes=8, Mini=256, Epochs=4, ValueSize=RawActor.X+1;
    private const float Gamma=.98f, Lambda=.95f;
    internal static void Run(ExperimentSettings s, int budget, int workers, string directory, int repeat, int horizon)
    {
        int decisions=horizon/repeat, batch=decisions*Episodes;
        if(budget%(horizon*Episodes)!=0) throw new ArgumentException("Бюджет должен делиться на число физических переходов в раунде PPO.");
        s.EpisodeSteps=horizon;
        s.HiddenLayers=new[]{RawActor.Actions*RawActor.Hidden};
        s.Gamma=Gamma; s.LearningRate=.0025f; s.BatchSize=Mini;
        s.EvaluationActionRepeat=repeat;
        var actor=new RawActor(s);
        float gradCheck=actor.Check(s,null);
        var actorAdam=new Ppo.Adam(actor.Parameters.Length); var valueAdam=new Ppo.Adam(ValueSize);
        var critic=new float[ValueSize]; var grad=new float[actor.Parameters.Length]; var vg=new float[ValueSize];
        var state=new float[batch*RawActor.State]; var values=new float[batch*ValueSize];
        var oldProb=new float[batch]; var oldValue=new float[batch]; var target=new float[batch];
        var rewards=new float[batch]; var adv=new float[batch]; var actions=new int[batch];
        var ends=new float[Episodes]; var captures=new int[Episodes]; var returns=new float[Episodes];
        var order=Enumerable.Range(0,batch).ToArray(); var shuffle=new RandomSource(s.Seed);
        float discount=MathF.Pow(Gamma,repeat);
        var parallel=new ParallelOptions{MaxDegreeOfParallelism=workers};
        var timer=Stopwatch.StartNew(); var history=new List<object>(); int rounds=budget/(Episodes*horizon);
        Span<float> hidden=stackalloc float[RawActor.Actions*RawActor.Hidden], logits=stackalloc float[4];
        Span<float> probs=stackalloc float[4], dz=stackalloc float[4];
        for(int round=0;round<rounds;round++)
        {
            Array.Clear(captures); Array.Clear(returns);
            Parallel.For(0,Episodes,parallel,e=>
            {
                int envSeed=Program.EpisodeSeed(s.Seed,round,e);
                var env=new TankEnvironment(s,envSeed); var noise=new RandomSource(unchecked(envSeed*971+917));
                float[] obs=new float[RawActor.X];
                Span<float> h=stackalloc float[RawActor.Hidden*4], z=stackalloc float[4], p=stackalloc float[4];
                for(int t=0;t<decisions;t++)
                {
                    int i=e*decisions+t, pos=i*RawActor.State;
                    env.Observe(obs); actor.Encode(obs,state,pos); actor.Forward(state,pos,h,z,p);
                    int a=LidarActor.Sample(p,noise); actions[i]=a; oldProb[i]=p[a];
                    Array.Copy(obs,0,values,i*ValueSize,obs.Length); values[(i+1)*ValueSize-1]=1;
                    oldValue[i]=LidarActor.Dot(values,i*ValueSize,critic);
                    float factor=1, total=0;
                    for(int k=0;k<repeat;k++)
                    {
                        var result=env.Step(a);
                        if(result.Terminated || result.Truncated!=(t==decisions-1 && k==repeat-1))
                            throw new InvalidOperationException("Неожиданное окончание учебного эпизода.");
                        captures[e]+=result.Captures; returns[e]+=result.Reward; total+=factor*result.Reward;
                        factor*=Gamma;
                    }
                    rewards[i]=total;
                }
                env.Observe(obs);
                float last=critic[ValueSize-1];
                for(int j=0;j<obs.Length;j++) last+=obs[j]*critic[j];
                ends[e]=last;
            });
            for(int e=0;e<Episodes;e++)
            {
                float next=ends[e], gae=0;
                for(int t=decisions-1;t>=0;t--)
                {
                    int i=e*decisions+t;
                    gae=rewards[i]+discount*next-oldValue[i]+discount*Lambda*gae;
                    next=oldValue[i]; adv[i]=gae; target[i]=gae+next;
                }
            }
            float mean=adv.Average(), std=MathF.Sqrt(adv.Average(v=>(v-mean)*(v-mean))+1e-8f);
            for(int i=0;i<batch;i++) adv[i]=(adv[i]-mean)/std;
            float rate=.0025f*(1f-.75f*round/rounds);
            for(int epoch=0;epoch<Epochs;epoch++)
            {
                for(int k=batch-1;k>0;k--) { int j=shuffle.Next(k+1); (order[k],order[j])=(order[j],order[k]); }
                for(int k=0;k<batch;k++)
                {
                    int i=order[k], pos=i*RawActor.State;
                    actor.Forward(state,pos,hidden,logits,probs);
                    Ppo.Objective(probs,actions[i],oldProb[i],adv[i],dz);
                    actor.Backward(state,pos,hidden,dz,grad);
                    float error=target[i]-LidarActor.Dot(values,i*ValueSize,critic);
                    for(int j=0;j<ValueSize;j++) vg[j]+=error*values[i*ValueSize+j];
                    if((k+1)%Mini==0)
                    {
                        float norm=MathF.Sqrt(grad.Sum(g=>g*g))/Mini;
                        if(norm>.5f) for(int j=0;j<grad.Length;j++) grad[j]*=.5f/norm;
                        actorAdam.Apply(actor.Parameters,grad,rate,Mini);
                        valueAdam.Apply(critic,vg,.004f,Mini);
                    }
                }
            }
            history.Add(new {transitions=(round+1)*Episodes*horizon,meanReturn=returns.Average(),
                capturesPer1000=1000.0*captures.Sum()/(Episodes*horizon)});
        }
        s.RandomizeWalls=false; s.RequireValid();
        var export=actor.Export(s,Path.Combine(directory,"weights.bin"));
        float exportError=actor.Check(s,export);
        using var profile=JsonDocument.Parse(s.ToJson());
        File.WriteAllText(Path.Combine(directory,"profile.json"),JsonSerializer.Serialize(profile.RootElement,Program.Format));
        var report=new { algorithm="PPO-raw", trainingSeed=s.Seed, trainingTransitions=budget, trainingDecisions=budget/repeat,
            trainingSeconds=timer.Elapsed.TotalSeconds, trainingEpisodeSteps=horizon, randomizeTrainingWalls=true,
            wallLayoutSeed=s.WallLayoutSeed, actionRepeat=repeat, learnedActorParameters=actor.Parameters.Length,
            rawInputs=32, activation="ReLU", actor="32 → 24 → 1, общие веса для четырёх поворотов; четыре обучаемых смещения",
            initialization="Случайные веса первого слоя и головы, нулевые смещения; независимая инициализация для каждого seed.",
            gammaPerPhysicalStep=Gamma, lambdaPerDecision=Lambda, clip=.2f, entropy=.008f, epochs=Epochs, minibatch=Mini,
            initialLearningRate=.0025f, finalLearningRate=.000625f, rawNetworkGradientCheck=gradCheck,
            ppoGradientCheck=Ppo.GradientCheck(), maxExportLogitError=exportError, history };
        File.WriteAllText(Path.Combine(directory,"training.json"),JsonSerializer.Serialize(report,Program.Format));
        Console.WriteLine($"PPO-raw seed={s.Seed}, переходов={budget}, повтор={repeat}, время={timer.Elapsed.TotalSeconds:F1} c");
    }
}
