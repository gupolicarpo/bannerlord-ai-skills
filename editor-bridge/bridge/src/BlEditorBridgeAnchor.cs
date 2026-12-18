using TaleWorlds.Engine;

namespace BLEditorBridge
{
    public class BlEditorBridgeAnchor : ScriptComponentBehavior
    {
        protected override void OnEditorInit()
        {
            base.OnEditorInit();
            BridgeLog.Write("Anchor OnEditorInit");
            if (!BlEditorBridgeSubModule.IsEditor)
            {
                BridgeLog.Write("not editor, inert");
                return;
            }
            BridgeServer.Start();
        }

        protected override void OnEditorTick(float dt)
        {
            base.OnEditorTick(dt);
            if (!BlEditorBridgeSubModule.IsEditor) return;
            BridgeCore.Pump("anchor", Scene);
        }
    }
}
