"""Native adapter for one known disposable router; all input recipients are re-resolved.
No coordinates, global keys, clipboard, sockets, shell commands or external terminals.
UI providers that expose only a canvas or only screenshots are intentionally unsupported.
"""
from __future__ import annotations

from dataclasses import replace
import re
import time
from device_window import Stop, check
from native_device_uia import (MENU, MENU_ITEM, TEXT, SLIDER, BUTTON, INVOKE, START, STOP,
        ITEM_NAMES, TERMINAL_ROLES, TERMINAL_CLASSES, normal)
from r1_smoke import COMMANDS, PRESET_MB, clean, prompt_at_end, response_evidence

STATE_VALUES = {'running':'running','started':'running','已启动':'running','运行中':'running',
                '正在运行':'running','stopped':'stopped','已停止':'stopped','已关闭':'stopped'}
WINDOW_PATTERN, TEXT_PATTERN, RANGE_VALUE = 10009,10014,10003


def node_state(item_status, help_text):
    """Guide fig. 66: State: Stopped/Running; ignore colors and 'Stopped for: N mins'."""
    found=[]
    for source,raw in (('status',item_status),('help',help_text)):
        for line in (raw or '').splitlines():
            token=line.strip().lstrip('•·').strip().casefold()
            named=re.fullmatch(r'(?:state|status|device state|状态|设备状态)\s*[:：]\s*(.+)',token)
            if named: found.append(STATE_VALUES.get(named.group(1).strip(),'unknown'))
            elif source=='status' and token: found.append(STATE_VALUES.get(token,'unknown'))
    known=set(found)
    if len(known)==1 and 'unknown' not in known:return known.pop()
    return None


class R1Runtime:
    def __init__(self,session,check_files,*,clock=time.monotonic,sleep=time.sleep):
        self.s,self.files,self.clock,self.sleep=session,check_files,clock,sleep
        self.original=session.t
        self.node=self.child=self.term=None
        self.h=None
        self.idle_text=None
        # Allow bounded guest boot. Individual UIA transactions keep their 2.2s deadline.
        self.s.deadline=time.monotonic()+155
        self.actions=0
        self.menu_requests=0
        self.first=True

    def tick(self): self.s.budget()

    def wait(self,fn,seconds,reason):
        deadline=self.clock()+seconds
        while True:
            self.tick()
            value=fn()
            now=self.clock()
            if value is not None and now<=deadline:return value
            if now>=deadline:raise Stop(reason)
            self.sleep(min(.1,max(0,deadline-now)))

    def check_files(self):
        try: target=self.files()
        except Exception:raise Stop('project_bytes_changed') from None
        check(target==self.original,'project_bytes_changed')

    def bind(self):
        self.check_files()
        self.s.preflight()
        self.node=self.s.node

    def same_node(self):
        s=self.s
        self.check_files()
        s.app_project()
        node=s.target_node()
        check(s.same_device(node,self.node),'session_changed')
        return node

    def workspace(self):
        s=self.s
        check(s.o.fg()==s.main and s.o.enabled(s.main) and s.o.visible(s.main)
              and not s.o.minimized(s.main),'not_hcl_foreground')
        if any(s.o.visible(h) and s.o.owned(h,s.main) for h in s.o.handles()):
            raise Stop('preexisting_surface')
        node=self.same_node()
        check(s.o.fg()==s.main,'not_hcl_foreground')
        return node

    def peek_state(self):
        # A recognized running device is not ours. Missing state never grants
        # power, but it need not prevent first reading this scoped properties form.
        node=self.workspace()
        check(not self.s.menu_roots(),'preexisting_surface')
        return node_state(node.CurrentItemStatus,node.CurrentHelpText)

    def state(self,expected):
        first,self.first=self.first,False
        # A different initial state is never appropriated. After an action wait for two
        # successive fresh state observations on the original node. No menu/click as evidence.
        def one():
            node=self.workspace()
            check(not self.s.menu_roots(),'preexisting_surface')
            state=node_state(node.CurrentItemStatus,node.CurrentHelpText)
            if state is None:
                if first: raise Stop('native_state_not_exposed')
                return None
            if first and state!=expected:return state
            return state if state==expected else None
        def stable():
            a=one()
            if a is None:return None
            self.sleep(.16)
            return a if one()==a else None
        return self.wait(stable,2 if first else 18,'no_'+expected+'_readback')

    def menu(self):
        s=self.s
        self.workspace()
        s.preflight()
        check(s.same_device(s.node,self.node),'session_changed')
        s.check_pre_menu()
        self.check_files()
        s.active_menu=s.active_item=None
        self.menu_requests+=1
        s.show_menu()
        def fresh():
            h=s.o.fg()
            check(h==s.main or s.o.owned(h,s.main),'not_hcl_foreground')
            self.same_node()
            menus=s.menu_roots()
            if not menus:return None
            check(len(menus)==1 and s.menu_target(menus[0]),'unbound_context_menu')
            s.check_menu_focus(menus[0])
            return menus[0]
        return self.wait(fresh,2.6,'new_menu_not_observed')

    def menu_action(self,m,value,wanted_state):
        s=self.s
        self.same_node()
        menus=s.menu_roots()
        check(len(menus)==1 and s.same(m,menus[0]) and s.menu_target(m),'unbound_context_menu')
        s.check_menu_focus(m)
        controls=[e for e in s.walk(m,stop=(MENU,MENU_ITEM))
                  if e.CurrentControlType==MENU_ITEM and not e.CurrentIsOffscreen]
        found=[e for e in controls if normal(e.CurrentName) in value]
        check(len(found)==1 and found[0].CurrentIsEnabled,'menu_action_unavailable')
        active=[normal(e.CurrentName) for e in controls
                if e.CurrentIsEnabled and normal(e.CurrentName) in START|STOP]
        node=self.same_node()
        observed=node_state(node.CurrentItemStatus,node.CurrentHelpText)
        if wanted_state is None:
            # Only the fixed, non-writing properties action may have unknown
            # state. Never apply this rule to Start/Stop/CLI, even on one R1.
            check(value==ITEM_NAMES["properties"] and observed!="running" and
                  not(set(active)&STOP) and len(active)<=1, 'contradictory_native_state')
        else:
            check(len(active)==1 and active[0] in (START if wanted_state=='stopped' else STOP)
                  and observed==wanted_state, 'contradictory_native_state')
        return found[0]

    def invoke_menu(self,kind,callback):
        s=self.s
        value=START if kind=='start' else STOP if kind=='stop' else ITEM_NAMES[kind]
        state=None if kind=='properties' else ('stopped' if kind=='start' else 'running')
        m=self.menu()
        item=self.menu_action(m,value,state)
        s.active_menu,s.active_item=m,item
        method=s.prepare_invoke(item)
        self.check_files()
        check(s.same(self.menu_action(m,value,state),item),'session_changed')
        s.check_menu_focus(m)
        callback()
        method()
        self.actions+=1

    def power(self,action,callback):
        check(action in ('start','stop') and not self.child,'unexpected_surface')
        if getattr(self.s,'composite_node',None) is not None:
            check(self.s.same_device(self.node,self.s.properties_proven_node),'model_unverified')
        self.invoke_menu(action,callback)

    def open(self,kind,callback):
        s=self.s
        check(kind in ITEM_NAMES and self.child is None,'unexpected_surface')
        s.t=replace(self.original,kind=kind)
        self.invoke_menu(kind,callback)
        h=self.wait(s.result_window,4,'new_dialog_not_verified')
        self.check_files()
        check(s.result_window()==h,'new_dialog_not_verified')
        self.h,self.child=h,s.ui.ElementFromHandle(h)
        check(self.h and self.child.CurrentNativeWindowHandle==h,'new_dialog_not_verified')

    def own_dialog(self,kind):
        s=self.s
        self.check_files()
        check(self.child is not None and s.t.kind==kind and s.result_window()==self.h
              and s.same(self.child,s.ui.ElementFromHandle(self.h)),'result_window_not_verified')
        return self.child

    def has_child(self):return self.child is not None

    def close_child(self):
        s=self.s
        d=self.own_dialog(s.t.kind)
        if s.t.kind=='properties':
            # Cancel is intentionally used: the original offline profile was already applied.
            buttons=[e for e in s.result_controls(d) if e.CurrentControlType==BUTTON
                     and normal(e.CurrentName) in {'cancel','取消'}]
            check(len(buttons)==1,'close_unavailable')
            pat=buttons[0].GetCurrentPattern(INVOKE)
            check(pat,'close_unavailable')
            closer=pat.QueryInterface(s.ty.IUIAutomationInvokePattern).Invoke
        else:
            pat=d.GetCurrentPattern(WINDOW_PATTERN)
            check(pat,'close_unavailable')
            closer=pat.QueryInterface(s.ty.IUIAutomationWindowPattern).Close
        self.own_dialog(s.t.kind)
        if s.t.kind=='cli':
            # Do not close an operator's half line, second query or mode change. Only a
            # positively observed idle snapshot from ready()/the specific transcript is eligible.
            check(self.idle_text is not None and clean(self.transcript())==self.idle_text
                  and prompt_at_end(self.idle_text), 'operator_input_in_progress')
        closer()
        def gone():
            if self.h in s.o.handles() and s.o.visible(self.h):return None
            if s.o.fg()!=s.main or not s.o.enabled(s.main):return None
            self.workspace()
            return True
        self.wait(gone,3,'owned_child_close_unverified')
        self.child=self.term=self.h=None

    def memory(self):
        s=self.s
        def sample():
            controls=list(s.result_controls(self.own_dialog('properties')))
            sliders=[e for e in controls if e.CurrentControlType==SLIDER]
            labels=[(e.CurrentName or '').strip() for e in controls if e.CurrentControlType==TEXT]
            check(len(sliders)==1 and len(controls)<=256,'memory_readback_unavailable')
            # Both the displayed MB label and the slider's actual range value are required.
            # Never interpret the slider's position (a possible index in a preset list) as MiB.
            numbers=[int(m.group(1)) for v in labels
                     if (m:=re.fullmatch(r'([1-9][0-9]{0,3})\s*(?:MB|MiB)',v,re.I))]
            check(len(numbers)==1,'memory_readback_unavailable')
            pat=sliders[0].GetCurrentPattern(RANGE_VALUE)
            check(pat,'memory_readback_unavailable')
            rv=pat.QueryInterface(s.ty.IUIAutomationRangeValuePattern)
            check(rv.CurrentMinimum<=numbers[0]<=rv.CurrentMaximum and rv.CurrentValue==numbers[0],
                  'memory_unit_or_readback_ambiguous')
            self.own_dialog('properties')
            return numbers[0]
        a=sample()
        check(sample()==a,'memory_readback_unstable')
        return a

    def terminal(self):
        s=self.s
        terms=[e for e in s.result_controls(self.own_dialog('cli')) if e.CurrentControlType in TERMINAL_ROLES
               and normal(e.CurrentClassName) in TERMINAL_CLASSES]
        check(len(terms)==1,'terminal_not_unique')
        t=terms[0]
        if self.term is None:self.term=t
        check(s.same(t,self.term),'terminal_replaced')
        return t

    def transcript(self):
        s=self.s
        terminal=self.terminal()
        pattern=terminal.GetCurrentPattern(TEXT_PATTERN)
        check(pattern,'terminal_text_not_exposed')
        span=pattern.QueryInterface(s.ty.IUIAutomationTextPattern).DocumentRange.Clone()
        span.MoveEndpointByRange(0,span,1)   # Take a bounded tail, not whole terminal history.
        span.MoveEndpointByUnit(0,0,-8192)
        text=span.GetText(8192)
        self.own_dialog('cli')
        check(isinstance(text,str) and len(text)<=8192,'terminal_text_not_exposed')
        return text

    def ready(self):
        def prompt():
            text=self.transcript()
            return text if prompt_at_end(text) else None
        value=self.wait(prompt,60,'no_verified_user_prompt')
        self.idle_text=clean(value)
        return value

    def automated_query(self,*_):
        # A Qt terminal exposes an editable shared buffer, not atomic compare-and-submit.
        # Sending WM_CHAR, Enter, UIA SetValue+Invoke, or global keys could execute a line
        # that changed AFTER the last snapshot. Do not even type a partial command.
        raise Stop('shared_console_requires_operator')

    def observe_query(self,before,command):
        check(command in COMMANDS and prompt_at_end(before),'no_verified_user_prompt')
        base=clean(before)
        phase='empty'
        def observe():
            nonlocal phase
            text=self.transcript()
            now=clean(text)
            check(now.startswith(base),'terminal_buffer_changed')
            delta=now[len(base):]
            if not delta:
                # A partial line erased by an operator is still their interaction, not our permission to close.
                if phase!='empty':raise Stop('operator_input_in_progress')
                return None
            if command.startswith(delta):
                phase='typing'
                return None
            line,sep,tail=delta.partition('\n')
            check(sep and line==command,'unexpected_operator_input')
            phase='submitted'
            body=tail.split('\n')
            prompts=[i for i,row in enumerate(body) if re.match(r'^\s*[<\[][^<>\[\]\s]+[>\]]',row)]
            if prompts:
                # A second command may appear between two reads or be partly typed at the
                # final prompt. Do NOT treat it as a failed response then stop somebody's work.
                check(prompts==[len(body)-1] and body[-1]==prompt_at_end(before),
                      'unexpected_operator_input')
                self.idle_text=now
                evidence=response_evidence(before,text,command)
                if evidence:return evidence
                raise Stop('no_verified_new_cli_response')
            return None
        try:
            return self.wait(observe,55,'no_verified_new_cli_response')
        except Stop as ex:
            if str(ex)=='no_verified_new_cli_response' and self.idle_text==base:
                if phase=='typing':raise Stop('operator_input_in_progress') from None
                if phase=='submitted':raise Stop('operator_command_pending') from None
            raise
