using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

namespace TanksAI.Core
{
    // SQLite's stable C ABI avoids a managed/provider dependency and works in Mono players.
    public sealed class SqliteDatabase : IDisposable
    {
#if UNITY_EDITOR_WIN || UNITY_STANDALONE_WIN || TANKSAI_WINDOWS
        private const string Library = "winsqlite3";
#else
        private const string Library = "sqlite3";
#endif
        private const int Row = 100, Done = 101;
        private static readonly IntPtr Transient = new IntPtr(-1);
        private IntPtr db;
        public string Path { get; private set; }
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_open_v2(byte[] filename, out IntPtr database, int flags, IntPtr vfs);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_close_v2(IntPtr database);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_busy_timeout(IntPtr database, int ms);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern IntPtr sqlite3_errmsg(IntPtr database);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_prepare_v2(IntPtr database, byte[] sql, int length, out IntPtr statement, IntPtr tail);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_finalize(IntPtr statement);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_step(IntPtr statement);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_bind_null(IntPtr s, int i);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_bind_int64(IntPtr s, int i, long v);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_bind_double(IntPtr s, int i, double v);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_bind_text(IntPtr s, int i, byte[] v, int length, IntPtr destructor);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_bind_blob(IntPtr s, int i, byte[] v, int length, IntPtr destructor);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_column_count(IntPtr s);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern IntPtr sqlite3_column_name(IntPtr s, int i);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_column_type(IntPtr s, int i);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern long sqlite3_column_int64(IntPtr s, int i);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern double sqlite3_column_double(IntPtr s, int i);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern IntPtr sqlite3_column_text(IntPtr s, int i);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern IntPtr sqlite3_column_blob(IntPtr s, int i);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_column_bytes(IntPtr s, int i);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern IntPtr sqlite3_backup_init(IntPtr destination, byte[] name, IntPtr source, byte[] sourceName);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_backup_step(IntPtr backup, int pages);
        [DllImport(Library, CallingConvention = CallingConvention.Cdecl)] private static extern int sqlite3_backup_finish(IntPtr backup);
        private static byte[] Utf8(string s) { return Encoding.UTF8.GetBytes(s + "\0"); }
        private static string Text(IntPtr ptr, int count = -1)
        {
            if (ptr == IntPtr.Zero) return "";
            if (count < 0) { count = 0; while (Marshal.ReadByte(ptr, count) != 0) count++; }
            var bytes = new byte[count]; Marshal.Copy(ptr, bytes, 0, count); return Encoding.UTF8.GetString(bytes);
        }
        public static string WritablePath(string path)
        {
            string absolute = System.IO.Path.GetFullPath(path);
            foreach (string part in absolute.Split(System.IO.Path.DirectorySeparatorChar, System.IO.Path.AltDirectorySeparatorChar))
                if (string.Equals(part, "saves", StringComparison.OrdinalIgnoreCase)) throw new IOException("Запись в архив saves запрещена.");
            for (string current = absolute; current != null; current = System.IO.Path.GetDirectoryName(current))
                if ((File.Exists(current) || Directory.Exists(current)) && (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0) throw new IOException("Для БД используйте обычный локальный путь без symlink/junction.");
            return absolute;
        }
        public SqliteDatabase(string path) : this(path, false) { }
        public SqliteDatabase(string path, bool readOnly)
        {
            Path = WritablePath(path);
            if (!readOnly) Directory.CreateDirectory(System.IO.Path.GetDirectoryName(Path));
            const int readOnlyFlag = 1, readWrite = 2, create = 4, uri = 0x40, fullMutex = 0x10000;
            int access = readOnly ? readOnlyFlag : readWrite | create;
            int rc = sqlite3_open_v2(Utf8(Path), out db, access | uri | fullMutex, IntPtr.Zero);
            if (rc != 0) { string error = db == IntPtr.Zero ? "SQLite open failed" : Text(sqlite3_errmsg(db)); Dispose(); throw new IOException(error); }
            Check(sqlite3_busy_timeout(db, 10000));
        }
        private void Check(int rc) { if (rc != 0) throw new IOException("SQLite " + rc + ": " + Text(sqlite3_errmsg(db))); }
        private IntPtr Prepare(string sql, object[] values)
        {
            if (db == IntPtr.Zero) throw new ObjectDisposedException(nameof(SqliteDatabase));
            Check(sqlite3_prepare_v2(db, Utf8(sql), -1, out IntPtr statement, IntPtr.Zero));
            try
            {
                for (int i = 0; i < values.Length; i++)
                {
                    object v = values[i]; int rc;
                    if (v == null) rc = sqlite3_bind_null(statement, i + 1);
                    else if (v is byte[] bytes) rc = sqlite3_bind_blob(statement, i + 1, bytes, bytes.Length, Transient);
                    else if (v is string text) { var utf8 = Utf8(text); rc = sqlite3_bind_text(statement, i + 1, utf8, utf8.Length - 1, Transient); }
                    else if (v is float || v is double || v is decimal) rc = sqlite3_bind_double(statement, i + 1, Convert.ToDouble(v));
                    else rc = sqlite3_bind_int64(statement, i + 1, Convert.ToInt64(v));
                    Check(rc);
                }
                return statement;
            }
            catch { sqlite3_finalize(statement); throw; }
        }
        public void Execute(string sql, params object[] values)
        {
            IntPtr s = Prepare(sql, values);
            try { int rc; do { rc = sqlite3_step(s); } while (rc == Row); if (rc != Done) Check(rc); }
            finally { sqlite3_finalize(s); }
        }
        public List<Dictionary<string, object>> Query(string sql, params object[] values)
        { return new List<Dictionary<string, object>>(ReadRows(sql, values)); }
        internal IEnumerable<Dictionary<string, object>> ReadRows(string sql, params object[] values)
        {
            IntPtr s = Prepare(sql, values);
            try
            {
                var names = new string[sqlite3_column_count(s)];
                for (int i = 0; i < names.Length; i++) names[i] = Text(sqlite3_column_name(s, i));
                int rc;
                while ((rc = sqlite3_step(s)) == Row)
                {
                    var record = new Dictionary<string, object>(names.Length);
                    for (int i = 0; i < names.Length; i++)
                    {
                        object v = null; int type = sqlite3_column_type(s, i);
                        if (type == 1) v = sqlite3_column_int64(s, i);
                        else if (type == 2) v = sqlite3_column_double(s, i);
                        else if (type == 3) v = Text(sqlite3_column_text(s, i), sqlite3_column_bytes(s, i));
                        else if (type == 4) { var bytes = new byte[sqlite3_column_bytes(s, i)]; if (bytes.Length > 0) Marshal.Copy(sqlite3_column_blob(s, i), bytes, 0, bytes.Length); v = bytes; }
                        record[names[i]] = v;
                    }
                    yield return record;
                }
                if (rc != Done) Check(rc);
            }
            finally { sqlite3_finalize(s); }
        }
        public object Scalar(string sql, params object[] values)
        { var rows = Query(sql, values); if (rows.Count == 0) return null; foreach (var value in rows[0].Values) return value; return null; }
        public void Transaction(Action action, bool immediate = true)
        { Execute(immediate ? "BEGIN IMMEDIATE" : "BEGIN"); try { action(); Execute("COMMIT"); } catch { Execute("ROLLBACK"); throw; } }
        public void Backup(string destination)
        {
            string path = WritablePath(destination);
            if (File.Exists(path)) throw new IOException("Файл назначения уже существует. Выберите новое имя.");
            using (var target = new SqliteDatabase(path))
            {
                IntPtr backup = sqlite3_backup_init(target.db, Utf8("main"), db, Utf8("main"));
                if (backup == IntPtr.Zero) throw new IOException(Text(sqlite3_errmsg(target.db)));
                int rc;
                try { rc = sqlite3_backup_step(backup, -1); }
                finally { target.Check(sqlite3_backup_finish(backup)); }
                if (rc != Done) target.Check(rc);
            }
        }
        public void Dispose() { if (db != IntPtr.Zero) { sqlite3_close_v2(db); db = IntPtr.Zero; } }
    }
}
