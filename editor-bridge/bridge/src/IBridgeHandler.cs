using Newtonsoft.Json.Linq;
using TaleWorlds.Engine;

namespace BLEditorBridge
{
    // Implemented by the hot-reloadable commands DLL (BLEditorBridge.Commands.dll).
    public interface IBridgeHandler
    {
        // Return BridgeCore.Deferred to reply later (set p.Response and p.Done yourself).
        JToken Execute(string cmd, JObject args, Scene scene, PendingCommand p);
        void Tick(Scene scene);
        bool Busy { get; }
        string Version { get; }
    }
}
