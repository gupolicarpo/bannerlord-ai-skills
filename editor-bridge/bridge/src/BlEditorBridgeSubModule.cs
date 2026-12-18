using TaleWorlds.Library;
using TaleWorlds.MountAndBlade;

namespace BLEditorBridge
{
    public class BlEditorBridgeSubModule : MBSubModuleBase
    {
        internal static bool IsEditor
        {
            get { return Common.ConfigName.Contains("wEditor"); }
        }

        protected override void OnSubModuleLoad()
        {
            base.OnSubModuleLoad();
            string config = Common.ConfigName;
            BridgeLog.Write("SubModule loaded, config=" + config);
            if (!IsEditor)
            {
                BridgeLog.Write("not editor, inert");
                return;
            }
            BridgeServer.Start();
        }

        protected override void OnApplicationTick(float dt)
        {
            base.OnApplicationTick(dt);
            if (!IsEditor) return;
            BridgeCore.Pump("app", null);
        }

        protected override void OnSubModuleUnloaded()
        {
            base.OnSubModuleUnloaded();
            if (IsEditor) BridgeServer.Stop();
        }
    }
}
