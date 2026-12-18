using System;
using System.Collections.Concurrent;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace BLEditorBridge
{
    public class PendingCommand
    {
        public JToken Id;
        public string Cmd;
        public JObject Args;
        public readonly ManualResetEventSlim Done = new ManualResetEventSlim(false);
        public volatile bool Cancelled;
        public string Response;
    }

    public static class BridgeServer
    {
        public static readonly ConcurrentQueue<PendingCommand> Queue = new ConcurrentQueue<PendingCommand>();
        private static readonly object Lock = new object();
        private static TcpListener _listener;
        private static Thread _thread;
        private static volatile bool _running;

        public static void Start()
        {
            lock (Lock)
            {
                if (_running) return;
                int port = 41917;
                try
                {
                    string env = Environment.GetEnvironmentVariable("BL_EDITOR_BRIDGE_PORT");
                    if (!string.IsNullOrEmpty(env)) port = int.Parse(env);
                    _listener = new TcpListener(IPAddress.Loopback, port);
                    _listener.Start();
                }
                catch (Exception e)
                {
                    BridgeLog.Write("Bind failure on port " + port + ": " + e.GetType().Name + ": " + e.Message);
                    _listener = null;
                    return;
                }
                _running = true;
                _thread = new Thread(AcceptLoop) { IsBackground = true, Name = "BLEditorBridgeAccept" };
                _thread.Start();
                BridgeLog.Write("Server started on 127.0.0.1:" + port);
            }
        }

        public static void Stop()
        {
            lock (Lock)
            {
                if (!_running) return;
                _running = false;
                try { _listener.Stop(); } catch { }
                _listener = null;
                BridgeLog.Write("Server stopped");
            }
        }

        private static void AcceptLoop()
        {
            while (_running)
            {
                try
                {
                    TcpClient client = _listener.AcceptTcpClient();
                    ThreadPool.QueueUserWorkItem(_ => Handle(client));
                }
                catch (Exception e)
                {
                    if (!_running) return;
                    BridgeLog.Write("Accept error: " + e.GetType().Name + ": " + e.Message);
                    Thread.Sleep(200);
                }
            }
        }

        private static void Handle(TcpClient client)
        {
            try
            {
                using (client)
                {
                    NetworkStream stream = client.GetStream();
                    stream.ReadTimeout = 5000;
                    string line = ReadLine(stream);
                    string response;
                    JToken id = null;
                    try
                    {
                        JObject req = JObject.Parse(line);
                        id = req["id"];
                        PendingCommand p = new PendingCommand
                        {
                            Id = id,
                            Cmd = (string)req["cmd"],
                            Args = req["args"] as JObject ?? new JObject()
                        };
                        Queue.Enqueue(p);
                        if (p.Done.Wait(14000))
                        {
                            response = p.Response;
                        }
                        else
                        {
                            p.Cancelled = true;
                            response = Reply(id, false, null, "timeout: the editor did not tick");
                        }
                    }
                    catch (Exception e)
                    {
                        response = Reply(id, false, null, "bad request: " + e.GetType().Name + ": " + e.Message);
                    }
                    byte[] bytes = Encoding.UTF8.GetBytes(response + "\n");
                    stream.Write(bytes, 0, bytes.Length);
                    stream.Flush();
                }
            }
            catch (Exception e)
            {
                BridgeLog.Write("Client error: " + e.GetType().Name + ": " + e.Message);
            }
        }

        private static string ReadLine(NetworkStream stream)
        {
            using (MemoryStream ms = new MemoryStream())
            {
                byte[] buf = new byte[4096];
                while (ms.Length < 1024 * 1024)
                {
                    int n = stream.Read(buf, 0, buf.Length);
                    if (n <= 0) break;
                    int nl = Array.IndexOf(buf, (byte)'\n', 0, n);
                    if (nl >= 0) { ms.Write(buf, 0, nl); break; }
                    ms.Write(buf, 0, n);
                }
                return Encoding.UTF8.GetString(ms.ToArray());
            }
        }

        public static string Reply(JToken id, bool ok, JToken result, string error)
        {
            JObject o = new JObject();
            o["id"] = id;
            o["ok"] = ok;
            if (ok) o["result"] = result ?? JValue.CreateNull();
            else o["error"] = error;
            return o.ToString(Formatting.None);
        }
    }
}
