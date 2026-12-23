namespace TanksAI.Core.Variant
{
    using System;

    internal sealed class Trial : global::ITrial
    {
        private const int BatchSize = 32;
        private readonly QNetwork network;
        private readonly float[][] inputs;
        private readonly int[] actions;
        private readonly float[] derivatives;

        public Trial(ExperimentSettings settings, int seed, float[][] inputs, int[] actions, float[] derivatives)
        {
            if (inputs.Length != BatchSize || actions.Length != BatchSize || derivatives.Length != BatchSize)
                throw new ArgumentException("Для проверки нужны ровно 32 примера.");
            network = new QNetwork(settings, new RandomSource(seed));
            this.inputs = inputs;
            this.actions = actions;
            this.derivatives = derivatives;
        }

        public void Batch()
        {
            network.ZeroGradients();
            for (int i = 0; i < BatchSize; i++)
            {
                network.Forward(inputs[i]);
                network.BackwardAction(actions[i], derivatives[i]);
            }
        }

        public float[][] Snapshot()
        {
            var blocks = network.ParameterBlocks;
            var snapshot = new float[4 * blocks.Count][];
            for (int i = 0; i < blocks.Count; i++)
            {
                var block = blocks[i];
                snapshot[4 * i] = (float[])block.Gradient.Clone();
                snapshot[4 * i + 1] = (float[])block.Value.Clone();
                snapshot[4 * i + 2] = (float[])block.FirstMoment.Clone();
                snapshot[4 * i + 3] = (float[])block.SecondMoment.Clone();
            }
            return snapshot;
        }

        public void Adam()
        {
            long before = network.Updates;
            network.Optimize(0.001f, 10f);
            if (network.Updates != before + 1)
                throw new InvalidOperationException("Счётчик Adam должен увеличиться ровно на один.");
        }
    }
}
