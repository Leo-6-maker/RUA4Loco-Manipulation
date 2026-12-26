            if state==2 and sent and not ready and n>=500:
                # Attribution at reference level only. A unique policy ID remains unobserved.
                stamps=[(j,k[3],k[4],len(k[5])) for j,k in enumerate(policies[first:],first)]
                live=[v for v in stamps if v[3]==14]
                if live:
                    old_end=max(w[4][-1] for w in witness if w[1]==epoch and w[0]<live[0][0])
                    current=commands[int(row[86])-1]
                    if owner.observation.time>old_end+.15 and row[86] and current[0]>policies[live[0][0]][0]+.15:
                        assert all(v[2]==live[0][2] and v[3]==14 for v in stamps[live[0][0]-first:])
                        assert math.dist(policies[-1][5],guard.live.target)<1e-6 and live[0][2]==guard.live.obs
                        assert guard.acknowledge('once','applied')
                        ready=True
                        record('reference_family',epoch,n,old_end,owner.observation.time,live[0][0],row[86])
            if state==3 and n==1002+epoch*extra and guard:
                record('revoke',epoch,n,guard.revoke('once'))
            if epoch and env.get("CONTRACT") and n==200:
                agent=ScriptAgent(Contract('return',tuple(policies[0][5]),env["CONTRACT"]),env["RUN"],epoch)
                record("contract",agent.spec.kind,agent.spec.anchor)
            if agent and n in (6280,6318,6320,7019,7082,7282):
                receipt=agent.observe(history[-201:],.005,row[3],state==3,post_samples=n-(1002+extra)+1 if state==3 else None)
                record("receipt",n,receipt)
                if n==6280:
                    agent.cancel("withdraw")
                    record("withdraw",n,agent.decide(receipt,clock(),"withdraw",epoch,True))
                if n==6320:
                    action=agent.decide(receipt,clock(),"fresh",epoch,ready and bool(paths) and fresh_enough(row))
                    record("choice",n,action,list(row[77:80]))
                    if action=="reverse3":
                        offer(n,row,True)
                if n==7082:
                    record("after_hold",n,agent.decide(receipt,clock(),"stale",epoch,True))
