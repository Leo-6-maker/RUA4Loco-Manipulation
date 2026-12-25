        from guard29 import FinalGate,Binding,prior_packet
        # Withhold at the last boundary, keeping the actual clock and captured content.
        previous=owner._send
        staged=[]
        def store(w):
            assert not owner.reference_enabled
            staged.append(w)
        owner._send=store
        mode.publish(String(data="HOME"))
        feed(1)
        until(lambda:bool(staged),1)
        old=staged[-1]
        stamp=old.time_trajectory[0]
        record("held",stamp,list(old.state_trajectory[0].value))
        feed(0)
        mode.publish(String(data="OCS2"))
        until(lambda:bool(policies and commands and owner.reference_enabled and owner.observation),.95)
        initial=policies[-1]
        record("reset",initial)
        assert stamp<initial[2] and exclusive()
        test=os.environ["ARM"]
        if test.startswith("legacy") or prior_packet("OCS2",1,0,stamp,initial[2]):
            previous(old)
            record("delayed",stamp)
            until(lambda:any(v[2]==stamp for v in policies),.6)
        else:
            record("dropped",stamp)
        feed(2)
        until(lambda:owner.ee_time>initial[2]+.08 and owner.observation.time==owner.ee_time,.5)
        old_count=sum(v[2]==stamp for v in policies)
        record("carry",old_count)
        if not test.startswith("legacy"):
            assert old_count==0
            gate=FinalGate(test)
            assert gate.reset(1,initial[2])
            def current():
                return owner.ee_state.as_state()+owner.base_state().as_state()
            payload=tuple(current())
            t=owner.ee_time
            born=clock()
            proposal=Binding(test,1,"grant",initial[2],len(policies),t,t,"world",payload)
            assert gate.authorize(proposal)
            def context():
                return dict(authorized=True,exclusive=exclusive(),clock=True,clear=True,same_epoch=True,enabled=owner.reference_enabled,
                obs=owner.observation.time,ee_stamp=owner.ee_time,age=clock()-born,payload=tuple(current()),actual=payload[:3],old=initial[4][:3])
            def dispatch(ts,v):
                w=owner._message([ts],[Pose.from_state(v[:7])],[Pose.from_state(v[7:])])
                record("atomic",ts,list(w.state_trajectory[0].value))
                previous(w)
            decision=gate.release(proposal,context,dispatch)
            record("release",decision)
            assert decision=='sent'
            until(lambda:any(v[2]==t and len(v[4])==14 for v in policies),.6)
            selected=next(v for v in policies if v[2]==t)
            assert max(abs(x-y) for x,y in zip(selected[4],payload,strict=True))<1e-6
            assert gate.acknowledge("grant","consumed")
            record("revoke",gate.revoke("grant"),gate.release(proposal,context,dispatch,True))
            assert not gate.reset(2,t)
        limit=clock()+.15
        while clock()<limit:spin()
        assert exclusive()
        record("complete",len(commands),len(policies),sum(v[2]==stamp for v in policies))
