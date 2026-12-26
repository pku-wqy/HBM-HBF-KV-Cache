// Compare event order, not wall time. Directory replies and retire stream come from TokenSim.
module tb_replay;
 reg clk=0,reset=1,valid=0,start_req=0,reuse=0,evict=0,new_root=0,probe_hbm=0,probe_hbf=0,parent_hbm=0,parent_hbf=0,self_hbf=0;
 reg [8:0] slot=0;
 reg [31:0] victim_id=0,parent_new=0,probe_id=0;
 reg [5:0] threshold=21;
 reg stage_ready=1,io_ready=1,done=0;
 wire ready,stage_valid,io_valid,decision_valid,hint_latched;
 wire [31:0] parent_query,stage_id,io_id;
 wire [5:0] q;wire [8:0] stage_src;wire [4:0] stage_dst,io_slot;
 kv_front dut(.*);
 integer f,op,a,b,d,expected,n,rc,k=0,ev=0,gr=0,retired=0,probes=0;
 reg [4095:0] name;
 task tick;
 begin #2 clk=1;#1 clk=0;#1;end
 endtask
 initial begin
  if(!$value$plusargs("file=%s",name))$fatal;
  f=$fopen(name,"r");if(!f)$fatal;
  tick;reset=0;
  while(!$feof(f))begin
   rc=$fscanf(f,"%d %d %d %d %d %d %d %d %d %d %d\n",op,slot,victim_id,parent_new,probe_id,new_root,a,b,d,expected,n);
   if(rc!=11)$fatal(1,"bad input");
   k=k+1;
   if(q!==n)$fatal(1,"q event %d %d vs %d",k,q,n);
   if(op==5)begin
    valid=0;
    if(!dut.inflight) tick;
    if(!dut.inflight) tick;
    if(!dut.inflight||io_id!==victim_id)$fatal(1,"retire mismatch event %d",k);
    done=1;tick;done=0;retired=retired+1;
   end else begin
    valid=1;start_req=op==1;reuse=op==3;evict=op==4;
    probe_hbm=a;probe_hbf=b;parent_hbm=a;parent_hbf=b;self_hbf=d;
    #1;if(!ready)$fatal;
    if(evict && parent_query!==probe_id)$fatal(1,"parent event %d",k);
    tick;
    if(start_req) begin probes=probes+1;if(hint_latched!==expected[0])$fatal(1,"hint %d",k);end
    if(evict)begin
      ev=ev+1;
      if(!decision_valid||stage_valid!==expected[0])$fatal(1,"decision %d",k);
      if(expected)begin
       gr=gr+1;if(stage_id!==victim_id||stage_src!==slot)$fatal;
      end
    end
   end
  end
  if(q!==0||retired!=gr||ev==0)$fatal;
  $display("PASS events=%0d probes=%0d evictions=%0d accepted=%0d retired=%0d mismatches=0",k,probes,ev,gr,retired);
 end
endmodule
