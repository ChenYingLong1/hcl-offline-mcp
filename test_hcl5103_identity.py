"""Regressions based on read-only HCL 5.10.3 desktop observations; these are fakes."""
from dataclasses import replace
import unittest
import native_device_uia as ui
import test_device_window as desk
from device_window import run

# Synthetic profile and short workspace path; keep the observed caption grammar.
WINPATH=r'C:\Users\Fixture\HclDemo\staged\MCPFlowR1\MCPFlowR1.net'
DIR=r'c:\users\fixture\hcldemo\staged\mcpflowr1'
def example():
    f=desk.SemanticTests();f.setUp()
    f.t=replace(f.t,project='MCPFlowR1',path=WINPATH,unique_project_directory=True,native_pair_sha256='a'*64)
    f.root.CurrentName=f'HCL - MCPFlowR1 [{DIR}]';f.root.CurrentClassName='Workspace'
    f.tree.CurrentName='';f.tree.CurrentClassName=ui.TOPOLOGY_TREE_QT_CLASS
    f.tree.CurrentAutomationId=ui.TOPOLOGY_TREE_QT_ID;f.tree.children.remove(f.sibling)
    f.node.CurrentName='R1';f.node.CurrentItemType=f.node.CurrentItemStatus=f.node.CurrentHelpText=''
    return f

class Desktop5103(unittest.TestCase):
    def test_complete_vendor_title_zero_or_one_ascii_space_not_guessing_truncation(self):
        f=example()
        for gap in ('',' '):
            self.assertIs(ui.vendor_directory_caption(f'HCL - mcpflowr1{gap}[{DIR}]',f.t),True)
        for title in (f'HCL - MCPFlowR1  [{DIR}]',f'HCL - MCPFlowR1\t[{DIR}]',
                      f'HCL - MCPFlowR1 [{DIR}]*','HCL - MCPFlowR1 [c:\\users\\…]',
                      r'HCL - MCPFlowR1 [c:\users\other\staged\mcpflowr1]',f'HCL - Else [{DIR}]',
                      f'HCL - MCPFlowR1 [{DIR}'):
            self.assertIsNot(ui.vendor_directory_caption(title,f.t),True,title)
    def test_single_unknown_model_probe_attributes_its_evidence(self):
        f=example();r=f.go(probe=True)
        self.assertEqual((r['status'],r['model_source'],f.d.calls),('simulated_target','reviewed_native_file_model_and_unique_uia_name',[]))
    def test_model_proof_may_instead_be_explicit_in_the_node(self):
        f=example();f.t=replace(f.t,native_pair_sha256=None);f.node.CurrentHelpText='Model: MSR36-20'
        self.assertEqual(f.go(probe=True)['model_source'],'uia_device_node')
    def test_nonpinned_other_device_duplicate_named_rows_wrong_native_provider_are_not_fallbacks(self):
        changes=[lambda f:setattr(f,'t',replace(f.t,native_pair_sha256=None)),
                 lambda f:setattr(f,'t',replace(f.t,unique_project_directory=False)),
                 lambda f:setattr(f.node,'CurrentHelpText','Model: MSR36-10'),
                 lambda f:f.tree.add(desk.E(ui.TREE_ITEM,'R2')),
                 lambda f:f.tree.add(desk.E(ui.TREE_ITEM,'R1')),
                 lambda f:setattr(f.tree,'CurrentClassName',ui.TOPOLOGY_TREE_QT_CLASS+'X'),
                 lambda f:setattr(f.tree,'CurrentAutomationId','x.'+ui.TOPOLOGY_TREE_QT_ID),
                 lambda f:setattr(f.root,'CurrentClassName','Other'),
                 lambda f:setattr(f.tree,'CurrentIsOffscreen',True),
                 lambda f:setattr(f.tree,'CurrentIsEnabled',False),
                 lambda f:setattr(f.root,'CurrentName',f.root.CurrentName+' *'),
                 lambda f:setattr(f.root,'CurrentName','HCL - MCPFlowR1 [c:\\users\\…]')]
        for change in changes:
            f=example();change(f);r=f.go(probe=True);self.assertEqual((r['status'],f.d.calls),('blocked',[]))
    def test_exact_qt_tree_must_be_direct_and_not_be_nested_in_model_palette(self):
        for label in ('Devices and links','设备与链路'):
            f=example();f.root.children.remove(f.tree);f.root.add(desk.E(ui.PANE,label,children=[f.tree]))
            self.assertEqual(f.go(probe=True)['status'],'blocked')
        f=example();f.tree.children.remove(f.node);f.tree.add(desk.E(ui.GROUP,'toolbar',children=[f.node]))
        self.assertEqual(f.go(probe=True)['status'],'blocked')
    def test_property_promotion_needs_independent_label_and_real_form(self):
        f=example();r=f.go();self.assertEqual((r['status'],r['model_source']),('simulated_transition','uia_properties_device_model'))
        for label in ('R1','384 MB','R1 (MSR36-10)','R10 (MSR36-20)'):
            f=example();f.dialogtitle='Configure R1';f.dialoglabel=label
            self.assertEqual(f.go()['status'],'unverified',label)
        f=example();f.result_parts=[desk.E(ui.TEXT,'384 MB')];self.assertEqual(f.go()['status'],'unverified')
    def test_no_bare_cli_even_after_independent_previous_call(self):
        f=example();self.assertEqual(f.go()['status'],'simulated_transition')
        f.d.curr=10;del f.d.nodes[30];del f.d.owners[30];f.t=replace(f.t,kind='cli')
        self.assertEqual(f.go(probe=True)['reason'],'model_unverified')
    def test_match_new_form_then_transition_only_on_same_exact_qt_node(self):
        f=example();s=ui.SemanticSession(f.t,f.d,f.d,f.d)
        r=run(f.t,s,lambda:None,probe_only=False)
        self.assertEqual(r['model_source'],'uia_properties_device_model')
        f.d.curr=10;del f.d.nodes[30];del f.d.owners[30];s.t=replace(f.t,kind='cli')
        self.assertIs(s.target_node(),f.node)
        f.tree.children.remove(f.node);f.tree.add(desk.E(ui.TREE_ITEM,'R1'))
        with self.assertRaisesRegex(Exception,'model_unverified'):s.target_node()
    def test_unknown_help_type_or_aria_does_not_become_absent_model(self):
        for field,value in (('CurrentHelpText','Type: F1090'),('CurrentItemType','Device Type: F1090'),
                            ('CurrentItemType','设备类型：F1090'),('CurrentHelpText','型号未知'),
                            ('CurrentAriaProperties','role=other'),('CurrentItemType','switch')):
            f=example();setattr(f.node,field,value)
            self.assertEqual(f.go(probe=True)['status'],'blocked',(field,value))
    def test_entire_qt_scope_needs_visible_enabled_ancestors_not_a_secondary_dialog(self):
        for hidden,enabled,role in [(True,True,ui.PANE),(False,False,ui.PANE),(False,True,ui.WINDOW)]:
            f=example();f.root.children.remove(f.tree);wrapper=desk.E(role,'',children=[f.tree])
            wrapper.CurrentIsOffscreen=hidden;wrapper.CurrentIsEnabled=enabled;f.root.add(wrapper)
            self.assertEqual(f.go(probe=True)['status'],'blocked')
    def test_active_dirty_tab_is_not_overridden_by_matching_workspace(self):
        f=example();tab=desk.E(ui.TAB_ITEM,'MCPFlowR1*');tab.CurrentIsSelected=True
        f.root.add(desk.E(ui.TAB,'Workspace',children=[tab]));self.assertEqual(f.go(probe=True)['status'],'blocked')
if __name__=='__main__':unittest.main()
