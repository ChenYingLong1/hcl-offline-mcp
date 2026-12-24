"""Redacted before/first-open/reopen/explicit-save topology from HCL 5.10.3."""
from pathlib import Path
import json,tempfile,unittest
from types import SimpleNamespace
from unittest.mock import patch,Mock
from bounded import Refused,fixed_directory
from r1_native_binding import check_native_shape,config_reference,review_current
from topology import digest
import test_r1_native_binding as binding
BASE=Path(__file__).parent/'example'/'hcl5103-single-r1-observed'
DIR=r'C:\HCLQA\staged\MCPFlowR1'
OLD=(BASE/'draft.net.txt').read_bytes()
OM=(BASE/'draft.json').read_bytes()
FM=(BASE/'explicit-save.json').read_bytes()
def net(which='reopen'):
    return (BASE/(which+'.net.txt')).read_bytes().replace(b'[SHORT_TEST_PROJECT]',DIR.encode()).replace(b'[GENERATED_MAC]',b'02-00-00-00-00-01')
class CurrentR1(unittest.TestCase):
    def test_three_distinct_genuine_shapes_never_approve_or_compare_generations(self):
        self.assertEqual(digest(FM),'319ef1d198e0726795764b3204a5038cd4326900624faeaeaad567e759e42ca0')
        self.assertEqual(check_native_shape(net('first-open'),OM,OLD,OM,DIR),'opened_draft_json')
        self.assertEqual(check_native_shape(net(),OM,OLD,OM,DIR),'opened_draft_json')
        self.assertEqual(check_native_shape(net(),FM,OLD,OM,DIR),'hcl_5_10_3_explicit_save')
        self.assertNotEqual(digest(net('first-open')),digest(net()))
        case=binding.R1Binding();case.setUp()
        try:
            case.net.write_bytes(net('first-open'))
            p=review_current(case.root,digest(case.net.read_bytes()),digest(OM))
            self.assertFalse(p['approval_granted']);self.assertFalse(p['writes'])
            with self.assertRaises(Refused):review_current(case.root,'0'*64,digest(OM))
        finally:case.doCleanups()
    def test_no_nearby_workingdir_paths_or_unobserved_json_workdir_tuple(self):
        for value in [r'C:\other\staged\MCPFlowR1',DIR+'-copy',DIR+'\\.',DIR+'\\..\\MCPFlowR1',r'\\server\share\MCPFlowR1','.',r'..\MCPFlowR1','"'+DIR+'"']:
            with self.subTest(value=value),self.assertRaises(Refused):
                check_native_shape(net().replace(DIR.encode(),value.encode()),FM,OLD,OM,DIR)
        with self.assertRaises(Refused):check_native_shape(net('first-open'),FM,OLD,OM,DIR)
    def test_formal_json_is_exactly_the_observed_shape(self):
        def d():return json.loads(FM)
        edits=[('resourceName','R2'),('resourceModel','MSR36-10'),('resourceCategory','router'),
               ('resourceVersion','CMW7.1.064-R0821P12'),('configPath',r'..\R1.cfg'),
               ('configPath',r'DeviceConfig\R2.cfg'),('extra','0')]
        for k,v in edits:
            x=d();x['deviceInfoList'][0][k]=v
            with self.subTest(k=k,v=v),self.assertRaises(Refused):
                check_native_shape(net(),json.dumps(x).encode(),OLD,OM,DIR)
        for k,v in [('name','Other'),('path','../somewhere'),('visibility',2),('label',['X']),('extra','')]:
            x=d();x['projectInfo'][k]=v
            with self.subTest(k=k),self.assertRaises(Refused):check_native_shape(net(),json.dumps(x).encode(),OLD,OM,DIR)
        for n in (0,2):
            x=d();x['deviceInfoList']*=n
            with self.assertRaises(Refused):check_native_shape(net(),json.dumps(x).encode(),OLD,OM,DIR)
        with self.assertRaises(Refused):
            check_native_shape(net(),FM.replace(b'"visibility":',b'"visibility":"2","visibility":'),OLD,OM,DIR)
    def test_ids_boards_models_coords_and_links_are_not_native_metadata(self):
        for a,b in [(b'device_id = 1',b'device_id = 2'),(b'MSR36 384',b'MSR36 512'),
                    (b'MSR36-20 R1',b'MSR36-20 R2'),(b'x = 260.0',b'x = 270.0'),
                    (b'        z =',b'        GE_0/0 = R2 GE_0/0\r\n        z =')]:
            with self.subTest(a=a),self.assertRaises(Refused):check_native_shape(net().replace(a,b),FM,OLD,OM,DIR)
    def test_native_call_and_local_operator_must_agree_no_fallback(self):
        case=binding.R1Binding();case.setUp()
        try:
            case.net.write_bytes(net('first-open'));expected=review_current(case.root,digest(case.net.read_bytes()),digest(OM))['native_pair_sha256']
            case.app.r1_local_approval_enabled=True
            provider=Mock(return_value=expected)
            with patch.dict('sys.modules',{'r1_local_consent':SimpleNamespace(current_pair=provider)}):
                with self.assertRaises(Refused):case.validate(None)
                with self.assertRaises(Refused):case.validate(expected,name='Other')
                self.assertEqual(provider.call_count,0)
                with self.assertRaises(Refused):case.validate('0'*64)
                self.assertEqual(case.validate(expected).native_pair_sha256,expected)
                case.app.native_r1_pair_sha256=expected
                with self.assertRaises(Refused):case.validate(expected)
                case.app.native_r1_pair_sha256=None
                provider.side_effect=Refused('expired')
                with self.assertRaises(Refused):case.validate(expected)
        finally:case.doCleanups()
    def test_only_absent_or_empty_fixed_relative_guest_config(self):
        phase='hcl_5_10_3_explicit_save'
        with tempfile.TemporaryDirectory() as t:
            where=Path(t)/'MCPFlowR1';where.mkdir();c=where/'DeviceConfig'
            with fixed_directory(where) as stage:
                self.assertEqual(config_reference(stage,phase),'file_absent');c.mkdir()
                self.assertEqual(config_reference(stage,phase),'file_absent')
                (c/'R1.cfg').touch();self.assertEqual(config_reference(stage,phase),'empty_file')
                (c/'R1.cfg').write_text('not reviewed')
                with self.assertRaises(Refused):config_reference(stage,phase)
                with self.assertRaises(Refused):config_reference(stage,"opened_draft_json")
if __name__=='__main__':unittest.main()
