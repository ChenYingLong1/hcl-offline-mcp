"""Synthetic, in-memory tests for the native trust boundary. These never open a socket, install a driver or run a VM."""
import contextvars,os,sys,threading,time,types,unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as D
from unittest.mock import patch,Mock

from . import collector_windows as w
from . import hcl_r1_native_collector as n
from .evidence import Blocked
from .test_evidence import GUID,CFG,A,H
from .test_transport import Q
from .transport import run_current

HM=lambda end=99:D(file_id=(1,2),end=end)
WR=object();B=lambda:D(project_path=A.net_path,native_pair=A.native_sha,gui_birth=(11,22),topo='topo3',
   vm_file=CFG,uuid=GUID,observed_state='poweroff',wrapper_open_cursor=WR,hcl_start=HM(),wrapper_start=HM(),seal=object())
LOCAL=lambda:D(gui_birth=(11,22),r1_wrapper_cursor=WR)
ARM=lambda:D(h=D(st=D(st_dev=1,st_ino=2),cursor=90,size=9),w=D(st=D(st_dev=1,st_ino=2),cursor=90,size=9))
TS=lambda fraction:'2026-12-23 11:00:00,'+fraction
WS=[TS('300')+" - WARNING: SimwareWrapperRequestHandler do_simware_start(['1', '0'])",TS('600')+' - INFO: SimwareVM start success',TS('600')+' - INFO: SimwareTopo startVM success']
class Collector(unittest.TestCase):
    def baseline(self,b):
        n.check_baseline(b,LOCAL(),A.net_path,A.native_sha,GUID,'topo3',CFG,ARM())
    def test_two_log_cutoffs_and_sealed_stopped_source(self):
        b=B()
        with patch.dict(sys.modules,{'single_r1_toolbar':D(is_local_power_baseline=lambda x:x is b)}):
            self.baseline(b)
            for k,v in (('project_path',A.net_path+'x'),('native_pair','0'*64),('gui_birth',(11,23)),('topo','topo2'),
                        ('vm_file',CFG+'x'),('uuid',GUID.replace('16bf','15bf')),('observed_state','running'),
                        ('wrapper_open_cursor',object()),('hcl_start',HM(98)),('wrapper_start',D(file_id=(99,2),end=99))):
                old=getattr(b,k);setattr(b,k,v)
                with self.subTest(k=k),self.assertRaises(Blocked):self.baseline(b)
                setattr(b,k,old)
            with self.assertRaises(Blocked):self.baseline(B())
    def test_new_start_requires_order_and_no_extra_device(self):
        n.check_start(WS,[H])
        for ws,hs in (([],[H]),(WS+WS[:1],[H]),(WS[::-1],[H]),(WS[1:],[H]),
                      ([WS[0].replace("'1'","'2'")]+WS[1:],[H]),(WS+[WS[0].replace('_start(','_stop(')],[H]),
                      (WS+['normal_close'],[H]),(WS,[]),(WS,[H,H]),([WS[0],WS[1],WS[2].replace('00,600','02,600')],[H])):
            with self.subTest(ws=ws,hs=hs),self.assertRaises(Blocked):n.check_start(ws,hs)
    def test_matches_current_request_identity_and_operator_scope(self):
        local=D(r1_session_root=Path('X'),enable_r1_loopback=True)
        class V:pass
        v=V();v.local=local;v.closed=False;v.readonly=False;v.root=local.r1_session_root
        v.thread=threading.get_ident();v.operation='hcl_r1_smoke_run';v.cli_mode='loopback';v.r1_command=Q
        cv=contextvars.ContextVar('mock_call',default=v)
        with patch.dict(sys.modules,{'r1_session_scope':D(_CALL=cv,View=V)}):
            self.assertEqual(n._scope(local),(v,Q))
            for k,x in (('readonly',True),('closed',True),('thread',0),('local',LOCAL()),('root','else'),
                        ('operation','status'),('cli_mode','auto'),('r1_command','save')):
                old=getattr(v,k);setattr(v,k,x)
                with self.subTest(k=k),self.assertRaises(Blocked):n._scope(local)
                setattr(v,k,old)
            tok=cv.set(None)
            with self.assertRaises(Blocked):n._scope(local)
            cv.reset(tok)
    def test_native_host_refuses_cross_request_and_repeat_even_same_two_commands(self):
        class Host:pass
        v=object();h=Host();before=(None,)*10+(v,Q)
        arm=D(before=before,failed=False,revoked=False,spent=False)
        with patch.dict(sys.modules,{'local_hcl':D(LocalHcl=Host)}),patch.object(n.os,'name','nt'),patch.object(n,'_RUNS',{h:arm}),patch.object(n,'_scope',return_value=(v,Q)),patch.object(n,'Source',return_value='trusted') as mk:
            with self.assertRaises(Blocked):n.trusted_current_r1(h,'display interface brief')
            self.assertEqual(n.trusted_current_r1(h,Q),'trusted')
            with self.assertRaises(Blocked):n.trusted_current_r1(h,Q)
            self.assertEqual(mk.call_count,1)
    def test_missing_ordinary_host_no_network(self):
        with patch.dict(sys.modules,{'local_hcl':D(LocalHcl=type('Other',(),{}))}),patch.object(n.os,'name','nt'),patch('socket.socket',side_effect=AssertionError):
            r=run_current(object(),Q)
        self.assertFalse(r['connect_attempted']);self.assertEqual(r['reason'],'native_local_MCP_host_required')
    def test_release_mappings_handle_leases_after_all_results(self):
        src=Mock()
        with patch.object(n.os,'name','nt'),patch.object(n,'trusted_current_r1',return_value=src),patch('r1_loopback.transport._exercise',return_value={'ok':1}):
            self.assertEqual(run_current(object(),Q),{'ok':1})
        src.close.assert_called_once();src.reset_mock()
        with patch.object(n.os,'name','nt'),patch.object(n,'trusted_current_r1',return_value=src),patch('r1_loopback.transport._exercise',side_effect=RuntimeError),self.assertRaises(RuntimeError):
            run_current(object(),Q)
        src.close.assert_called_once()
    def test_oracle_output_and_uart_identity(self):
        u='server,'+A.route.pipe
        txt='name="topo3-device1"\nUUID="'+GUID+'"\nCfgFile="'+CFG.replace('\\','\\\\')+'"\nVMState="running"\nuart1="0x03f8,4"\nuartmode1="'+u+'"\nsecret="not retained"'
        d=w.vbox_fields(txt);self.assertTrue(w._cfg_matches(d['CfgFile'],CFG));self.assertNotIn('secret',d)
        self.assertEqual(n.powered_uart_modes(d),(u,))
        for st in ('off','',None):
            with self.assertRaises(Blocked):n.powered_uart_modes(dict(d,uart1=st))
        with self.assertRaises(Blocked):w.vbox_fields(txt+'\nVMState="poweroff"')
    def test_missing_or_old_cursor_is_not_authority(self):
        with self.assertRaises(Blocked):w.bookmark_from_fixed(Path('unopened'),None,-1,time.time())
    def test_all_three_native_com_routes_must_match_progid_classid_and_implementation(self):
        import ntpath
        root=r'C:\Program Files\Oracle\VirtualBox'
        values={}
        for name,cls,mode,img in w.COM_CLASSES:
            values[name+r'\CLSID']=cls
            values['CLSID\\'+cls+'\\'+mode]=ntpath.join(root,img)
        self.assertEqual(len(w.validate_com_view(values.__getitem__,root)),3)
        for k,orig in list(values.items()):
            values[k]=('{01234567-89ab-cdef-0123-456789abcdef}' if k.endswith('CLSID') else r'D:\MuMu\Other.dll')
            with self.subTest(k=k),self.assertRaises(Blocked):w.validate_com_view(values.__getitem__,root)
            values[k]=orig
    def test_oracle_service_changes_before_after_facts_no_valid_readback(self):
        output=b'name="topo3-device1"\nUUID="'+GUID.encode()+b'"\nCfgFile="C:\\old"\nVMState="running"'
        with patch.object(w,'ensure_vbox_service',side_effect=[(1,1,1,1),(1,2,1,1)]),patch.object(w.subprocess,'CREATE_NO_WINDOW',0,create=True),patch.object(w.subprocess,'run',return_value=D(returncode=0,stdout=output,stderr=b'')):
            with self.assertRaisesRegex(Blocked,'server_changed'):w.get_vm('topo3-device1',manager_lease=True)
        with patch.object(w,'ensure_vbox_service',side_effect=Blocked('mixed')),patch.object(w.subprocess,'run') as run:
            with self.assertRaises(Blocked):w.get_vm('topo3-device1',manager_lease=True)
            run.assert_not_called()
