"""Simulated two-stage host contract; no Windows session or local GUI."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest

from bounded import Refused
from hcl_stdio import dispatch
from plan import build, validate_plan
import test_offline as base
import topology as t
from windows_bridge import (
    ContextMenuPixel, DevicePixel, DialogPixel, EvidenceLevel, HclTarget, LiveHitTest,
    MenuItemPixel, Operation, Rect, SessionPin, WINDOWS_MCP_PROFILE,
    WindowFrame, WindowsMcpCoordinator, SyntheticRecorder, bind_isolated_target,
)

PLAN=t.loads((Path(__file__).parent/"example"/"generic-plan.json").read_bytes())
TARGET=HclTarget("Cloud-Lab", "a"*64,"b"*64,"R3","MSR36-20")
SESSION=SessionPin(r"C:\Sandbox\Cloud-Lab\Cloud-Lab.net",r"C:\HCL\SimwareClient.exe",
                   "c"*64,66,77,TARGET.archive_sha256,TARGET.draft_sha256)
SCREEN=Rect(0,0,1920,1080)
WINDOW=Rect(40,40,1600,1000)
CANVAS=Rect(110,180,1400,850)
ROUTER=DevicePixel("obj-R3","R3","MSR36-20",Rect(300,360,344,410),"stopped")
MENU=ContextMenuPixel(SESSION.hwnd,ROUTER.item_id,"frame-1",Rect(322,385,480,498),
                     (MenuItemPixel("Start",Rect(328,398,474,420),True,"start-menu-item"),
                      MenuItemPixel("Configure",Rect(328,428,474,450),True,"configure-menu-item")))


def frame(number, **changed):
    source=WindowFrame("frame-"+str(number),0,format(number,"x")*64,EvidenceLevel.SYNTHETIC,
        WINDOWS_MCP_PROFILE,SESSION.exe_path,SESSION.exe_sha256,SESSION.pid,
        SESSION.hwnd,SESSION.hwnd,SESSION.project_file,SESSION.origin_draft_sha256,"Cloud-Lab","H3C Cloud Lab",
        SCREEN,WINDOW,CANVAS,96,True,True,(ROUTER,))
    return replace(source,**changed)


def transition():
    return [frame(1),frame(2,menu=MENU),frame(3,devices=(replace(ROUTER,run_state="running"),))]


class StockClientTrap:
    async def call_tool(self, name, arguments):
        raise AssertionError("The stock coordinate-only client must never receive a click.")


class FakeObserver:
    def __init__(self,frames,**hit_override):
        self.frames=list(frames)
        self.time=5_000_000_000
        self.override=hit_override

    def clock(self):
        return self.time

    async def capture(self,target):
        self.time+=10_000_000
        answer=self.frames.pop(0)
        # Explicit nonzero fixture timestamps are not rewritten.
        return answer if answer.time_ns else replace(answer,time_ns=self.time)

    async def hit_test(self,frame,target):
        self.time+=10_000_000
        item=LiveHitTest(frame.capture_id,self.time,SESSION.hwnd,SESSION.pid,
                         frame.window,frame.screen,frame.dpi,SESSION.hwnd,frame.image_sha256,
                         target,target.required_run_state or "unknown")
        return replace(item,**self.override)


class Sequence(unittest.IsolatedAsyncioTestCase):
    async def drive(self,script,*, operation=Operation.START, pin=SESSION, error_on=0,
                    evidence=EvidenceLevel.SYNTHETIC, **overrides):
        fake=FakeObserver(script,**overrides)
        recorder=SyntheticRecorder(error_on)
        guard=WindowsMcpCoordinator(StockClientTrap(),fake,pin,evidence=evidence,
                                    clock=fake.clock,recorder=recorder)
        result=await guard.request(TARGET,operation)
        self.assertEqual(result["downstream_click_attempts"],len(recorder.calls))
        self.assertFalse(result["retry_performed"])
        return result,recorder.calls

    async def test_only_two_exact_clicks_and_mock_result_never_live(self):
        result,calls=await self.drive(transition())
        self.assertEqual(result["status"],"simulated_transition")
        self.assertFalse(result["native_action_verified"])
        self.assertEqual(calls,[("Click",{"loc":[322,385],"button":"right"}),
                                ("Click",{"loc":[401,409],"button":"left"})])

    async def test_configure_own_dialog_only(self):
        owned=DialogPixel(68,SESSION.hwnd,ROUTER.item_id,"device_configuration")
        seq=[frame(1),frame(2,menu=MENU),frame(3,foreground_before=68,foreground_after=68,dialog=owned)]
        result,calls=await self.drive(seq,operation=Operation.CONFIGURE)
        self.assertEqual(result["status"],"simulated_transition")
        self.assertEqual(calls[-1][1]["loc"],[401,439])
        foreign=[*seq[:2],replace(seq[2],dialog=replace(owned,device_item_id="wrong"))]
        stopped,_=await self.drive(foreign,operation=Operation.CONFIGURE)
        self.assertEqual(stopped["reason"],"requested_device_configuration_dialog_not_observed")
        behind=[*seq[:2],replace(seq[2],foreground_before=SESSION.hwnd,foreground_after=SESSION.hwnd)]
        impermissible,_=await self.drive(behind,operation=Operation.CONFIGURE)
        self.assertEqual(impermissible["reason"],"requested_device_configuration_dialog_not_observed")


    async def test_fresh_foreground_does_not_prove_pixel_app(self):
        for updates in [{"pixel_application":"ChatGPT"},{"pixel_application":"Microsoft Edge"},
                        {"pixel_project":"Other"},{"native_origin_draft_sha256":"0"*64},{"native_project_file":r"C:\Other\Cloud-Lab\Cloud-Lab.net"},
                        {"exe_sha256":"d"*64},{"pid":76},{"foreground_after":89},{"unoccluded":False},
                        {"physical_pixels_verified":False},{"provider":"older-mcp"},{"time_ns":1}]:
            with self.subTest(updates=updates):
                result,calls=await self.drive([frame(1,**updates)])
                self.assertEqual(result["status"],"blocked")
                self.assertEqual(calls,[])

    async def test_wrong_target_duplicate_offscreen_state_unknown_no_click(self):
        for nodes in [(replace(ROUTER,model="F1090"),),(replace(ROUTER,label="R4"),),
                      (ROUTER,replace(ROUTER,label="r3")),(ROUTER,replace(ROUTER,label="R4")),
                      (replace(ROUTER,item_id=""),),
                      (replace(ROUTER,bounds=Rect(10,10,50,50)),),
                      (replace(ROUTER,run_state="unknown"),)]:
            result,calls=await self.drive([frame(1,devices=nodes)])
            self.assertEqual(result["status"],"blocked")
            self.assertEqual(calls,[])

    async def test_immediate_hit_must_match_and_be_recent(self):
        for hit in [{"target_owner_hwnd":68},{"dpi":144},{"time_ns":1},
                    {"capture_id":"previous"},{"window":Rect(20,30,1500,920)}]:
            result,calls=await self.drive([frame(1)],**hit)
            self.assertEqual(result["reason"],"last_moment_focus_or_hit_test_failed")
            self.assertEqual(calls,[])

    async def test_last_moment_pixel_or_run_state_disagreement(self):
        for hit in [{"image_sha256":"0"*64},{"device_run_state":"running"}]:
            result,calls=await self.drive([frame(1)],**hit)
            self.assertEqual(result["reason"],"point_semantics_or_pixels_changed")
            self.assertEqual(calls,[])

    async def test_non_atomic_live_click_is_blocked_even_with_perfect_pixels(self):
        perfect=[replace(f,evidence=EvidenceLevel.LIVE) for f in transition()]
        result,calls=await self.drive(perfect,evidence=EvidenceLevel.LIVE,target_bound_dispatch_available=True)
        self.assertEqual(result["reason"],"coordinate_click_cannot_bind_to_expected_hwnd")
        self.assertEqual(calls,[])
        self.assertFalse(result["native_action_verified"])

    async def test_context_rpc_answer_does_not_establish_menu_or_same_focus(self):
        for next_frame in [
            frame(2,foreground_before=555,foreground_after=555,menu=MENU),
            frame(2,pixel_application="ChatGPT",menu=MENU),
            frame(2,dpi=144,menu=MENU),
            frame(2,menu=None),
            frame(2,menu=replace(MENU,device_item_id="different")),
            frame(2,menu=replace(MENU,opened_after_capture="foreign")),
            frame(2,image_sha256="1"*64,menu=MENU),
            frame(2,menu=replace(MENU,entries=(MenuItemPixel("Start all",MENU.bounds,True,"start-all"),))),
            frame(2,menu=replace(MENU,entries=(MENU.entries[0],MENU.entries[0]))),
        ]:
            result,calls=await self.drive([frame(1),next_frame])
            self.assertEqual(result["status"],"unverified")
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0][1]["button"],"right")

    async def test_missing_final_state_or_click_failure_does_not_retry(self):
        a,calls=await self.drive([frame(1),frame(2,menu=MENU),frame(3)])
        self.assertEqual(a["reason"],"device_running_not_observed")
        self.assertEqual(len(calls),2)
        b,calls=await self.drive(transition(), error_on=1)
        self.assertEqual(b["reason"],"context_click_not_acknowledged")
        self.assertEqual(len(calls),1)

    async def test_host_scope_fails_closed_before_capturing(self):
        for pin in [replace(SESSION,project_file=r"C:\Different\Other.net"),
                    replace(SESSION,exe_path=r"C:\Edge\msedge.exe"),
                    replace(SESSION,archive_sha256="9"*64),
                    replace(SESSION,project_file=r"\\remote\Share\Cloud-Lab\Cloud-Lab.net")]:
            result,calls=await self.drive([],pin=pin)
            self.assertEqual(result["reason"],"no_exact_isolated_target")
            self.assertEqual(calls,[])


class ReadOnlyTools(unittest.TestCase):
    setUp=base.Fixture.setUp
    tearDown=base.Fixture.tearDown

    def test_verify_archive_and_name_before_any_host_invocation(self):
        first=validate_plan(self.root,PLAN)
        staged=build(self.root,PLAN,first["plan_sha256"])
        args=(self.root,PLAN["project"],staged["archive_sha256"])
        target=bind_isolated_target(*args,"RouterA")
        self.assertEqual(target.model,"MSR36-20")
        self.assertEqual(target.archive_sha256,staged["archive_sha256"])
        with self.assertRaises(Refused):
            bind_isolated_target(*args,"missing")
        with self.assertRaises(Refused):
            bind_isolated_target(self.root,PLAN["project"],"0"*64,"RouterA")

    def test_default_mcp_tool_only_returns_capability_and_rejects_loc(self):
        state=dispatch(self.root,None,"hcl_windows_bridge_status",{})
        self.assertEqual(state["status"],"not_connected")
        self.assertEqual(state["registered_action_tools"],[])
        for params in [{"loc":[322,385]},{"host":"127.0.0.1"},{"verified":True},
                       {"path":"other.net"},{"foreground_hwnd":66}]:
            with self.subTest(params=params),self.assertRaises(Refused):
                dispatch(self.root,None,"hcl_windows_bridge_status",params)
