using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

namespace TanksAI.Core
{
    internal sealed class GpuException : InvalidOperationException
    {
        internal GpuException(string message) : base(message) { }
    }

    // OpenCL 1.2. Только GPU и одна последовательная очередь, принадлежащая потоку обучения.
    internal sealed class OpenClDevice : IDisposable
    {
#if UNITY_STANDALONE_WIN || UNITY_EDITOR_WIN || TANKSAI_WINDOWS
        private const string Library = "OpenCL.dll";
#else
        private const string Library = "libOpenCL.so.1";
#endif
        private const ulong Gpu = 1UL << 2;
        private const uint DeviceName = 0x102B;
        private const ulong ReadWrite = 1;
        private IntPtr context, queue, program;
        private readonly List<IntPtr> buffers = new List<IntPtr>();
        private readonly List<(IntPtr kernel, UIntPtr count)> commands = new List<(IntPtr, UIntPtr)>();
        internal string Name { get; private set; }

        internal OpenClDevice(string source)
        {
            try
            {
                IntPtr device = FindGpu();
                var name = new byte[512];
                Check(clGetDeviceInfo(device, DeviceName, (UIntPtr)name.Length, name, IntPtr.Zero));
                Name = Encoding.UTF8.GetString(name).TrimEnd('\0').Trim();
                context = clCreateContext(IntPtr.Zero, 1, ref device, IntPtr.Zero, IntPtr.Zero, out int error);
                Check(error);
                queue = clCreateCommandQueue(context, device, 0, out error);
                Check(error);
                IntPtr code = Marshal.StringToHGlobalAnsi(source);
                try { program = clCreateProgramWithSource(context, 1, ref code, IntPtr.Zero, out error); }
                finally { Marshal.FreeHGlobal(code); }
                Check(error);
                Check(clBuildProgram(program, 1, ref device, "-cl-std=CL1.2", IntPtr.Zero, IntPtr.Zero));
            }
            catch (Exception error) when (error is DllNotFoundException || error is EntryPointNotFoundException || error is BadImageFormatException)
            {
                Dispose();
                throw new GpuException("Не найден драйвер OpenCL. Обновите драйвер видеокарты или выберите CPU.");
            }
            catch { Dispose(); throw; }
        }

        private static IntPtr FindGpu()
        {
            int result = clGetPlatformIDs(0, null, out uint count);
            if (result == 0 && count > 0)
            {
                var platforms = new IntPtr[count];
                Check(clGetPlatformIDs(count, platforms, out _));
                foreach (var platform in platforms)
                    if (clGetDeviceIDs(platform, Gpu, 1, out IntPtr device, IntPtr.Zero) == 0 && device != IntPtr.Zero)
                        return device;
            }
            throw new GpuException("Видеокарта с OpenCL не найдена. Проверьте драйвер или выберите CPU.");
        }

        private static void Check(int error)
        {
            if (error != 0) throw new GpuException($"Ошибка OpenCL ({error}). Проверьте драйвер и память GPU или выберите CPU.");
        }

        internal IntPtr Allocate(int length)
        {
            var buffer = clCreateBuffer(context, ReadWrite, (UIntPtr)checked(length * sizeof(float)), IntPtr.Zero, out int error);
            Check(error);
            buffers.Add(buffer);
            return buffer;
        }

        // Аргументы и размеры привязываются один раз для неизменной архитектуры эксперимента.
        internal void Schedule(string name, int count, params object[] arguments)
        {
            var kernel = clCreateKernel(program, name, out int error);
            Check(error);
            commands.Add((kernel, (UIntPtr)count));
            for (uint i = 0; i < arguments.Length; i++)
            {
                switch (arguments[i])
                {
                    case IntPtr buffer: Check(SetBuffer(kernel, i, (UIntPtr)IntPtr.Size, ref buffer)); break;
                    case int integer: Check(SetInt(kernel, i, (UIntPtr)sizeof(int), ref integer)); break;
                    case float scalar: Check(SetFloat(kernel, i, (UIntPtr)sizeof(float), ref scalar)); break;
                    default: throw new ArgumentException("Неверный аргумент OpenCL.");
                }
            }
        }

        internal void Execute()
        {
            foreach (var command in commands)
            {
                var count = command.count;
                Check(clEnqueueNDRangeKernel(queue, command.kernel, 1, IntPtr.Zero, ref count, IntPtr.Zero, 0, IntPtr.Zero, IntPtr.Zero));
            }
        }

        // Блокирующий обмен не оставляет в драйвере ссылки на перемещаемые массивы .NET.
        internal void Write(IntPtr buffer, float[] values) =>
            Check(clEnqueueWriteBuffer(queue, buffer, 1, UIntPtr.Zero, (UIntPtr)checked(values.Length * sizeof(float)), values, 0, IntPtr.Zero, IntPtr.Zero));
        internal void Read(IntPtr buffer, float[] values) =>
            Check(clEnqueueReadBuffer(queue, buffer, 1, UIntPtr.Zero, (UIntPtr)checked(values.Length * sizeof(float)), values, 0, IntPtr.Zero, IntPtr.Zero));

        public void Dispose()
        {
            foreach (var command in commands) clReleaseKernel(command.kernel);
            commands.Clear();
            foreach (var buffer in buffers) clReleaseMemObject(buffer);
            buffers.Clear();
            if (program != IntPtr.Zero) { clReleaseProgram(program); program = IntPtr.Zero; }
            if (queue != IntPtr.Zero) { clReleaseCommandQueue(queue); queue = IntPtr.Zero; }
            if (context != IntPtr.Zero) { clReleaseContext(context); context = IntPtr.Zero; }
        }

        [DllImport(Library)] private static extern int clGetPlatformIDs(uint n, [Out] IntPtr[] platforms, out uint count);
        [DllImport(Library)] private static extern int clGetDeviceIDs(IntPtr platform, ulong type, uint n, out IntPtr device, IntPtr count);
        [DllImport(Library)] private static extern int clGetDeviceInfo(IntPtr device, uint key, UIntPtr size, [Out] byte[] value, IntPtr actual);
        [DllImport(Library)] private static extern IntPtr clCreateContext(IntPtr properties, uint n, ref IntPtr device, IntPtr callback, IntPtr data, out int error);
        [DllImport(Library)] private static extern IntPtr clCreateCommandQueue(IntPtr context, IntPtr device, ulong flags, out int error);
        [DllImport(Library)] private static extern IntPtr clCreateProgramWithSource(IntPtr context, uint count, ref IntPtr code, IntPtr lengths, out int error);
        [DllImport(Library)] private static extern int clBuildProgram(IntPtr program, uint n, ref IntPtr device, string options, IntPtr callback, IntPtr data);
        [DllImport(Library)] private static extern IntPtr clCreateBuffer(IntPtr context, ulong flags, UIntPtr size, IntPtr host, out int error);
        [DllImport(Library)] private static extern IntPtr clCreateKernel(IntPtr program, string name, out int error);
        [DllImport(Library, EntryPoint = "clSetKernelArg")] private static extern int SetBuffer(IntPtr kernel, uint index, UIntPtr size, ref IntPtr buffer);
        [DllImport(Library, EntryPoint = "clSetKernelArg")] private static extern int SetInt(IntPtr kernel, uint index, UIntPtr size, ref int value);
        [DllImport(Library, EntryPoint = "clSetKernelArg")] private static extern int SetFloat(IntPtr kernel, uint index, UIntPtr size, ref float value);
        [DllImport(Library)] private static extern int clEnqueueNDRangeKernel(IntPtr queue, IntPtr kernel, uint dim, IntPtr offset, ref UIntPtr global, IntPtr local, uint wait, IntPtr events, IntPtr result);
        [DllImport(Library)] private static extern int clEnqueueWriteBuffer(IntPtr queue, IntPtr buffer, uint blocking, UIntPtr offset, UIntPtr size, [In] float[] src, uint wait, IntPtr events, IntPtr result);
        [DllImport(Library)] private static extern int clEnqueueReadBuffer(IntPtr queue, IntPtr buffer, uint blocking, UIntPtr offset, UIntPtr size, [Out] float[] dst, uint wait, IntPtr events, IntPtr result);
        [DllImport(Library)] private static extern int clReleaseKernel(IntPtr kernel);
        [DllImport(Library)] private static extern int clReleaseMemObject(IntPtr buffer);
        [DllImport(Library)] private static extern int clReleaseProgram(IntPtr program);
        [DllImport(Library)] private static extern int clReleaseCommandQueue(IntPtr queue);
        [DllImport(Library)] private static extern int clReleaseContext(IntPtr context);
    }
}
