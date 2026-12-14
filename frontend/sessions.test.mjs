import test from "node:test";
import assert from "node:assert/strict";
import {sessions, period, weeks} from "./sessions.ts";

test("Day changes reconcile to rounded balances across months and years",()=>{
 const days=sessions([
  {date:"2025-12-31",A:100.004},{date:"2026-01-02",A:100.006},
  {date:"2026-01-05",A:99},{date:"2026-01-06",A:110}
 ],100,[],"A")
 assert.deepEqual(days.map(d=>d.cents),[0,1,-101,1100])
 assert.equal(period(days.slice(1)).cents,1000)
 assert.ok(Math.abs(period(days.slice(1)).change-100*(110/100.004-1))<1e-9)
})

test("Session dates, not signals, attach orders to the correct strategy",()=>{
 const session="2026-01-02",order={session,signal:"2025-12-31",rule:"A",status:"filled"}
 const days=sessions([{date:session,A:101}],100,[order,{...order,rule:"B"},{...order,status:"order cap"}],"A")
 assert.equal(days[0].orders.length,2)
 assert.equal(days[0].fills,1)
 assert.equal(days[0].cents,100)
})

test("Flat sessions break streaks and count toward the denominator",()=>{
 const days=[1,2,0,3,-2,-3,-1,0].map((cents,i)=>({cents,date:i,before:100,balance:100,fills:0}))
 const s=period(days)
 assert.deepEqual([s.longWin,s.longLoss,s.wins,s.losses,s.flat],[2,3,3,3,2])
 assert.equal(s.best.date,3)
 assert.equal(s.worst.date,5)
})

test("Monday to Friday grid handles leap years and partial weeks",()=>{
 assert.equal(weeks("2024-02").at(-1)[3],"2024-02-29")
 assert.equal(weeks("2026-11")[0][0],"2026-11-02")
 assert.deepEqual(weeks("2026-11").at(-1),["2026-11-30","","","",""])
 assert.equal(weeks("2025-02").length,4)
})
