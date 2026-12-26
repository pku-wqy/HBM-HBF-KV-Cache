// Independent predictive model: one ordered list includes the not-yet-staged output.
module tb_front;
 reg clk=0, reset=1,valid,start_req,reuse,evict,new_root,probe_hbm,probe_hbf,parent_hbm,parent_hbf,self_hbf;
 reg [8:0] slot;
 reg [31:0] victim_id,parent_new,probe_id;
 reg [5:0] threshold=21;
 reg stage_ready,io_ready,done;
 wire ready,stage_valid,io_valid,decision_valid,hint_latched;
 wire [31:0] parent_query,stage_id,io_id;
 wire [5:0] q;wire [8:0] stage_src;wire [4:0] stage_dst,io_slot;
 kv_front dut(.*);
 reg [31:0] parents[0:511],list[0:31],ids[0:511];
 reg roots[0:511],seen[0:511],feature[0:511];
 reg h=0,busy=0,st=0,permit,found,dup,sent,take,prev;
 integer n=0,rp=0,wp=0,k,j,r,step=0,sid=0,lastsrc=0,seed=726,action;
 integer grants=0,denials=0,stalls=0,full=0,at21=0,fin=0,simul=0;
 task check;
 begin
   if(q!==n || q>32 || hint_latched!==h || stage_valid!==st ||
      ready!==(!st||stage_ready) || io_valid!==((n>st)&&!busy) ||
      stage_dst!==wp || io_slot!==rp) $fatal(1,"status cycle %d q=%d ref=%d",step,q,n);
   if(st && (stage_id!==list[n-1] || stage_src!==lastsrc)) $fatal(1,"stage mismatch %d",step);
   if(n>st && io_id!==list[0]) $fatal(1,"head mismatch %d",step);
 end endtask
 task tick;
 begin
   #2; check;
   if(step>=513 && step<=521)
     $display("WAVE %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d",step-513,victim_id,ready,dut.parent_pending,stage_ready,stage_valid,stage_valid?stage_id:0,q,dut.n,dut.push,decision_valid,slot);
   found=0;dup=self_hbf;
   for(k=0;k<n;k=k+1) begin
     if(list[k]==(start_req?probe_id:parents[slot])) found=1;
     if(list[k]==victim_id)dup=1;
   end
   sent=st && stage_ready;
   take=valid && (!st||stage_ready);
   prev=take && !start_req && !reuse && evict;
   if(prev && (parent_query!==parents[slot] || victim_id!==ids[slot])) $fatal(1,"metadata");
   permit=prev && !dup && n<32 && (roots[slot]||found||parent_hbm||parent_hbf)
          && (n<threshold||feature[slot]||seen[slot]);
   if(prev && n==32)full=full+1;
   if(prev && n==21)at21=at21+1;
   if(!ready)stalls=stalls+1;
   if(take && start_req) h=probe_hbm||probe_hbf||found;
   if(take && !start_req) begin
     if(reuse)seen[slot]=1;
     else begin
       parents[slot]=parent_new;roots[slot]=new_root;seen[slot]=0;
       feature[slot]=h;ids[slot]=sid;
     end
   end
   if(done && busy)begin
     for(k=0;k<n-1;k=k+1)list[k]=list[k+1];
     n=n-1;rp=(rp+1)%32;busy=0;fin=fin+1;
     if(sent)simul=simul+1;
   end else if(io_valid && io_ready)busy=1;
   if(sent)begin wp=(wp+1)%32;st=0;end
   if(prev)lastsrc=slot;
   if(permit)begin list[n]=victim_id;n=n+1;st=1;grants=grants+1;end
   else if(prev)denials=denials+1;
   #1 clk=1; #1 clk=0; #1;
   if(decision_valid!==prev || (prev && stage_valid!==permit)) $fatal(1,"decision cycle %d",step);
   check;step=step+1;
 end endtask
 task init_inputs;
 begin
 valid=1; start_req=0; reuse=0; evict=0; slot=0;victim_id=0;parent_new=0;probe_id=0;
 new_root=1;probe_hbm=0;probe_hbf=0;parent_hbm=0;parent_hbf=0;self_hbf=0;
 stage_ready=1;io_ready=0;done=0;
 end endtask
 initial begin
  init_inputs;
  #1 clk=1;#1 clk=0;reset=0;
  start_req=1; tick;start_req=0;
  for(j=0;j<512;j=j+1) begin slot=j;sid=j+1;parent_new=j;new_root=(j==0 || j>=3);tick;end
  $dumpfile("burst.vcd"); $dumpvars(0,dut);
  // 1 is pending only in the output when 2 arrives. Hold 2 under backpressure.
  evict=1;slot=0;victim_id=1;sid=600;tick;
  slot=1;victim_id=2;sid=601;tick;
  if(n!=2)$fatal;
  stage_ready=0;slot=2;victim_id=3;sid=602;repeat(3)tick;
  stage_ready=1;tick;if(n!=3)$fatal;
  $dumpoff;
  // Reach 21 then force low value reject, republish, accept and fill 32.
  for(j=3;j<21;j=j+1)begin slot=j;victim_id=ids[j];sid=600+j;tick;end
  slot=21;victim_id=ids[21];sid=621;tick;if(n!=21)$fatal;
  for(j=22;j<34;j=j+1)begin
    slot=j;evict=0;reuse=1;tick;
    reuse=0;evict=1;victim_id=ids[j];sid=600+j;tick;
  end
  if(n!=32)$fatal;
  for(j=0;j<20000;j=j+1)begin
   if(!valid || take)begin
    r=$random(seed);slot=r;valid=(r[15:12]!=0);action=r[19:16];
    start_req=action<2;reuse=(action>=2 && action<5);evict=action>=5;
    victim_id=ids[slot];sid=$random(seed)&1023;
    parent_new=$random(seed)&1023;probe_id=$random(seed)&1023;
    {new_root,probe_hbm,probe_hbf,parent_hbm,parent_hbf,self_hbf}=$random(seed);
   end
   r=$random(seed);stage_ready=r[0];io_ready=r[1];done=busy && r[2] && r[3];
   tick;
  end
  valid=0;stage_ready=1;io_ready=1;
  repeat(80)begin done=busy;tick;end
  if(n!=0||fin!=grants||!full||!at21||!simul)$fatal;
  $display("PASS front cycles=%0d accept=%0d reject=%0d stalls=%0d q21=%0d q32=%0d simultaneous_push_retire=%0d drained=%0d",step,grants,denials,stalls,at21,full,simul,fin);
 end
endmodule

