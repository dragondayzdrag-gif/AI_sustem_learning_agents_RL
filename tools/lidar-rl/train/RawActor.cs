using System;
using System.IO;
using System.Linq;
using System.Numerics;
using TanksAI.Core;

// Одна сеть оценивает каждое действие по тем же сырым лучам, повёрнутым в его сторону.
internal sealed class RawActor
{
    internal const int X=32, Hidden=24, Actions=4, State=X*Actions;
    private const int B=Hidden*X, Head=B+Hidden;
    internal readonly float[] Parameters = new float[Head+Hidden+Actions];
    private readonly int[,] cycle = new int[Actions,X];
    internal RawActor(ExperimentSettings s)
    {
        var degrees=s.LidarAngles();
        var ring=degrees.Select(angle=>((int)Math.Round(angle/22.5)+16)%16).ToArray();
        int[] center={12,4,0,8};
        if (s.LidarRotate || ring.Length!=16 || ring.Distinct().Count()!=16)
            throw new ArgumentException("Нужно 16 равномерно расположенных неподвижных лучей.");
        for(int a=0;a<Actions;a++)
            for(int j=0;j<16;j++)
            {
                int source=Array.IndexOf(ring,(j+center[a])%16)*2;
                cycle[a,j*2]=source; cycle[a,j*2+1]=source+1;
            }
        var rng=new RandomSource(s.Seed);
        for(int i=0;i<B;i++) Parameters[i]=rng.Normal()*MathF.Sqrt(2f/X);
        for(int j=0;j<Hidden;j++) Parameters[Head+j]=rng.Normal()*.08f;
    }
    internal void Encode(float[] obs,float[] state,int pos)
    {
        for(int a=0;a<Actions;a++)
            for(int j=0;j<X;j++) state[pos+a*X+j]=obs[cycle[a,j]];
    }
    private float Neuron(float[] state,int pos,int j)
    {
        int start=j*X, width=Vector<float>.Count, i=0;
        var v=Vector<float>.Zero;
        for(;i<=X-width;i+=width) v+=new Vector<float>(state,pos+i)*new Vector<float>(Parameters,start+i);
        float y=Parameters[B+j]+Vector.Dot(v,Vector<float>.One);
        for(;i<X;i++) y+=state[pos+i]*Parameters[start+i];
        return Math.Max(0,y);
    }
    internal void Forward(float[] state,int pos,Span<float> hidden,Span<float> z,Span<float> p)
    {
        float max=float.NegativeInfinity;
        for(int a=0;a<Actions;a++)
        {
            float sum=Parameters[Head+Hidden+a];
            for(int j=0;j<Hidden;j++)
            {
                float h=Neuron(state,pos+a*X,j); hidden[a*Hidden+j]=h; sum+=Parameters[Head+j]*h;
            }
            max=Math.Max(max,z[a]=sum);
        }
        float total=0;
        for(int a=0;a<Actions;a++) total+=p[a]=MathF.Exp(z[a]-max);
        for(int a=0;a<Actions;a++) p[a]/=total;
    }
    internal void Backward(float[] state,int pos,ReadOnlySpan<float> hidden,ReadOnlySpan<float> dz,float[] grad)
    {
        int width=Vector<float>.Count;
        for(int a=0;a<Actions;a++)
        {
            float g=dz[a];
            grad[Head+Hidden+a]+=g;
            for(int j=0;j<Hidden;j++)
            {
                float h=hidden[a*Hidden+j];
                if(h<=0) continue;
                grad[Head+j]+=g*h;
                float gh=g*Parameters[Head+j];
                grad[B+j]+=gh;
                int dest=j*X, source=pos+a*X, i=0;
                var scale=new Vector<float>(gh);
                for(;i<=X-width;i+=width)
                    (new Vector<float>(grad,dest+i)+scale*new Vector<float>(state,source+i)).CopyTo(grad,dest+i);
                for(;i<X;i++) grad[dest+i]+=gh*state[source+i];
            }
        }
    }
    internal QNetwork Export(ExperimentSettings settings,string file)
    {
        var net=new QNetwork(settings,new RandomSource(1));
        float[] first=net.ParameterBlocks[0].Value, second=net.ParameterBlocks[1].Value;
        Array.Clear(first); Array.Clear(second);
        for(int a=0;a<Actions;a++)
        {
            for(int j=0;j<Hidden;j++)
            {
                int unit=a*Hidden+j;
                for(int i=0;i<X;i++) first[unit*X+cycle[a,i]]=Parameters[j*X+i];
                first[Actions*Hidden*X+unit]=Parameters[B+j];
                second[a*Actions*Hidden+unit]=Parameters[Head+j];
            }
            second[Actions*Actions*Hidden+a]=Parameters[Head+Hidden+a];
        }
        using var writer=new BinaryWriter(File.Create(file));
        foreach(var block in net.ParameterBlocks) BinaryArrays.Write(writer,block.Value);
        return net;
    }
    internal float Check(ExperimentSettings s,QNetwork export)
    {
        var env=new TankEnvironment(s,s.Seed+1009);
        var rng=new RandomSource(517);
        var grad=new float[Parameters.Length]; var obs=new float[X]; var state=new float[State];
        Span<float> h=stackalloc float[Actions*Hidden], p=stackalloc float[4], z=stackalloc float[4];
        Span<float> dz=stackalloc float[4];
        float max=0;
        for(int i=0;i<256;i++)
        {
            env.Observe(obs); Encode(obs,state,0); Forward(state,0,h,z,p);
            if(export!=null)
            {
                float[] zz=export.Forward(obs);
                for(int a=0;a<4;a++) max=Math.Max(max,Math.Abs(zz[a]-z[a]));
            }
            else if(i==0)
            {
                for(int a=0;a<4;a++) dz[a]=rng.Uniform(-.25f,.25f);
                Backward(state,0,h,dz,grad);
                const float delta=.0005f;
                for(int k=0;k<Parameters.Length;k++)
                {
                    float old=Parameters[k]; Parameters[k]=old+delta; Forward(state,0,h,z,p);
                    double plus=0; for(int a=0;a<4;a++) plus+=(double)dz[a]*z[a];
                    Parameters[k]=old-delta; Forward(state,0,h,z,p);
                    double minus=0; for(int a=0;a<4;a++) minus+=(double)dz[a]*z[a];
                    Parameters[k]=old;
                    max=Math.Max(max,Math.Abs((float)((plus-minus)/(2*delta))-grad[k]));
                }
            }
            var r=env.Step(rng.Next(4));
            if(r.Done) env.Reset();
        }
        if(!float.IsFinite(max) || max>.002f) throw new InvalidOperationException($"Проверка актора: {max:G3}");
        return max;
    }
}
