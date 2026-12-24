"""0.4.5 synthetic data, no UIA/OS/keyboard/virtual machine activity."""
from unittest import TestCase
from unittest.mock import Mock
from dataclasses import replace
from test_hcl5103_identity import example
from test_device_window import E
from native_device_uia import TREE_ITEM, SLIDER, TEXT, LINK, BUTTON, MENU, MENU_ITEM, SemanticSession
from r1_native_runtime import R1Runtime
from r1_smoke import cycle,COMMANDS

class Frontstage(TestCase):
    def test_public_reason_stays_closed_but_preserves_enumerated_identity_evidence(self):
        for alter,why in ((lambda f:f.tree.add(E(TREE_ITEM,'R2')),'topology_has_multiple_rows'),
                          (lambda f:setattr(f.node,'CurrentHelpText','Type: F1090'),'explicit_node_model_conflicts'),
                          (lambda f:setattr(f.node,'CurrentItemType','unknown'),'unexpected_row_type_or_aria'),
                          (lambda f:setattr(f,'t',replace(f.t,native_pair_sha256=None)),'no_exact_native_file_pair')):
            f=example();alter(f);r=f.go(probe=True)
            self.assertEqual((r['reason'],r['identity_gate'],f.d.calls),('model_unverified',why,[]))
    def test_absent_qt_name_bstr_is_equivalent_to_empty_not_any_arbitrary_class(self):
        f=example();f.tree.CurrentName=None
        self.assertEqual(f.go(probe=True)['identity_gate'],'bound_unique_r1')
        f.tree.CurrentName='Another tree'
        self.assertEqual(f.go(probe=True)['status'],'blocked')
    def test_real_adapter_synthetic_shape_opens_properties_without_state_never_starts(self):
        f=example()
        f.runstate='Start'
        f.d.IUIAutomationRangeValuePattern=object()
        sl=E(SLIDER);sl.CurrentMinimum=128;sl.CurrentMaximum=2048;sl.CurrentValue=384
        def cancel():
            f.d.nodes.pop(30,None);f.d.owners.pop(30,None);f.d.curr=10;f.d.calls.append('cancel')
        f.result_parts=[E(TEXT,'Memory:'),sl,E(TEXT,'384 MB'),E(LINK,'Device info'),E(BUTTON,'OK'),E(BUTTON,'Cancel',callback=cancel)]
        s=SemanticSession(f.t,f.d,f.d,f.d);t=[0.]
        io=R1Runtime(s,lambda:f.t,clock=lambda:t[0],sleep=lambda n:t.__setitem__(0,t[0]+n))
        out=cycle(io,COMMANDS[1],mode='observe_operator')
        self.assertEqual(f.d.calls,['menu','invoke','cancel'])
        self.assertTrue(out['configuration']['matches'])
        self.assertEqual(out['reason'],'native_state_not_exposed')
        self.assertIsNone(out['power']['initial'])
        self.assertTrue(out['requests']['properties'])
        self.assertFalse(any(out['requests'][k] for k in ('start','stop','cli','submit')))

from types import SimpleNamespace as NS
import native_device_uia as u
def rect(x,y,x2,y2):return NS(left=x,top=y,right=x2,bottom=y2)
def changing_qt():
    f=example();d=f.d;n=f.node;t=f.tree;idx=[-2100000000]
    # Numeric values are synthetic; the 42, this HWND, 4, signed provider-id
    # structure / stable parent and regenerating leaf are observed on Windows.
    def row(e):
        idx[0]+=1
        e.CurrentFrameworkId='Qt';e.CurrentProviderDescription='[pid: demo; qwindows.dll]'
        e.CurrentBoundingRectangle=rect(35,40,215,60)
        e.GetRuntimeId=lambda j=idx[0]:(42,10,4,j)
        return e
    t.CurrentBoundingRectangle=rect(15,35,215,268)
    t.GetRuntimeId=lambda:(42,10,4,-2147482200)
    row(n);first,next0=d.GetFirstChildElement,d.GetNextSiblingElement
    def fresh(e):
        if e is not t:return first(e)
        p=row(E(TREE_ITEM,'R1',callback=f.popmenu));p.parent=t
        p.virtual=True
        return p
    def after(e):
        if getattr(e,'virtual',False):return t.children[1] if len(t.children)>1 else None
        return next0(e)
    d.GetFirstChildElement=fresh;d.GetNextSiblingElement=after
    d.CompareElements=lambda a,b:False if a.CurrentControlType==TREE_ITEM and b.CurrentControlType==TREE_ITEM else a is b
    return f
class VirtualQtRow(TestCase):
    def test_distinct_wrappers_and_runtime_suffix_only_for_one_fixed_row(self):
        f=changing_qt()
        self.assertEqual(f.go(probe=True)['identity_gate'],'bound_unique_r1')
        self.assertEqual(f.d.calls,[])
        r=f.go()
        self.assertEqual((r['status'],r['model_source'],f.d.calls),
             ('simulated_transition','uia_properties_device_model',['menu','invoke']))
    def test_negative_process_parent_bounds_provider_role_runtime_prefix_changed(self):
        from copy import copy
        for mode in ('process','tree','bounds','provider','framework','rowtype','prefix','unexpected_child_id','empty_rect','wrong_scope'):
            f=changing_qt();s=u.SemanticSession(f.t,f.d,f.d,f.d)
            a=f.d.GetFirstChildElement(f.tree);b=f.d.GetFirstChildElement(f.tree)
            self.assertTrue(s.same_device(a,b))
            if mode=='process':b.CurrentProcessId+=1
            if mode=='tree':
                other=copy(f.tree);b.parent=other
            if mode=='bounds':b.CurrentBoundingRectangle=rect(36,40,215,60)
            if mode=='empty_rect':b.CurrentBoundingRectangle=rect(35,40,35,60)
            if mode=='provider':b.CurrentProviderDescription='otherqwindows.dll'
            if mode=='framework':b.CurrentFrameworkId='Other'
            if mode=='rowtype':b.CurrentControlType=u.LIST_ITEM
            if mode=='prefix':b.GetRuntimeId=lambda:(42,999,4,-2)
            if mode=='unexpected_child_id':b.GetRuntimeId=f.tree.GetRuntimeId
            if mode=='wrong_scope':s.t=replace(f.t,native_pair_sha256=None)
            self.assertFalse(s.same_device(a,b),mode)
    def test_equal_names_and_bounds_never_allow_extra_or_hidden_rows_or_second_tree(self):
        for x in ('R2','R1','second_tree'):
            f=changing_qt();s=u.SemanticSession(f.t,f.d,f.d,f.d)
            a=f.d.GetFirstChildElement(f.tree);b=f.d.GetFirstChildElement(f.tree)
            if x=='second_tree':
                from copy import copy
                second=copy(f.tree);second.children=[];f.root.add(second)
            else:
                extra=E(TREE_ITEM,x);extra.CurrentIsOffscreen=True;f.tree.add(extra)
            self.assertFalse(s.same_device(a,b),x)
            self.assertEqual(f.d.calls,[])

    def test_false_wrapper_identity_excludes_hidden_disabled_nested_ancestors_and_unexpected_direct_text(self):
        cases=('hidden','disabled','nested','text_visible','text_hidden','different_pid')
        for mode in cases:
            f=changing_qt();s=u.SemanticSession(f.t,f.d,f.d,f.d)
            a=f.d.GetFirstChildElement(f.tree);b=f.d.GetFirstChildElement(f.tree)
            if mode.startswith('text'):
                sibling=E(u.TEXT,'R2');sibling.CurrentIsOffscreen=mode.endswith('hidden');f.tree.add(sibling)
            else:
                f.root.children.remove(f.tree)
                container=E(u.WINDOW if mode=='nested' else u.PANE,'',children=[f.tree]);f.root.add(container)
                if mode=='disabled':container.CurrentIsEnabled=False
                if mode=='hidden':container.CurrentIsOffscreen=True
                if mode=='different_pid':container.CurrentProcessId+=1
            self.assertFalse(s.same_device(a,b),mode)
            self.assertFalse(s.only_native_leaf(a),mode)
            self.assertEqual(f.d.calls,[],mode)
