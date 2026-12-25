                # Single complete target under the existing owner's callback and publisher.
                if study and not sent and window<=n<195:
                    ee=owner.ee_state.as_state()
                    t=owner.observation.time
                    same=abs(owner.ee_time-t)<1e-6
                    gap=math.dist(reset[:3],xyz)
                    fresh=(same and fresh_enough(row) and t>=policies[first][4])
                    ok=(fresh and max(gap,math.dist(ee[:3],xyz),math.dist(ee[:3],reset[:3]))<=.01 and min(s[13],s[14],row[84],row[85])>=0)
                    record("check",epoch,n,gap,t-owner.ee_time,ok)
                    if ok:
                        assert exclusive() and not requests and not owner.trajectory_started and not owner.has_goal() and not owner.target_has_base
                        assert all(x[4]==policies[first][4] and x[5]==reset for x in policies[first:])
                        q=owner.base_state().as_state()
                        content=tuple(ee+q)
                        guard=FinalGate(os.getcwd())
                        assert guard.reset(epoch,policies[first][4])
                        item=Binding(os.getcwd(),epoch,'once',policies[first][4],len(policies),t,owner.ee_time,'world',content)
                        assert guard.authorize(item)
                        def ctx():
                            return dict(enabled=owner.reference_enabled,exclusive=exclusive(),authorized=state==2,
                            obs=owner.observation.time,ee_stamp=owner.ee_time,age=max(clock()-row[3],clock()-commands[-1][0],clock()-policies[-1][0]),
                            clock=0<=clock()-row[3]<.03,clear=not requests and min(s[13],s[14],row[84],row[85])>=0,
                            actual=xyz,old=reset[:3],same_epoch=epoch==item.epoch,
                            payload=tuple(owner.ee_state.as_state()+owner.base_state().as_state()))
                        def commit(ts,payload):
                            from go2_x5_planning.ee_trajectory import Pose
                            w=owner._message([ts],[Pose.from_state(payload[:7])],[Pose.from_state(payload[7:])])
                            values=list(w.state_trajectory[0].value)
                            assert len(values)==14 and math.dist(values,payload)<1e-6
                            record("submit",epoch,n,q,ee,xyz,ts,values,len(policies),len(commands))
                            emit(w)
                        decision=guard.release(item,ctx,commit)
                        record("decision",epoch,n,decision)
                        assert decision=="sent"
                        sent=True
