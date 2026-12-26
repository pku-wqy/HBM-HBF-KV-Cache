// New prototype. External: address directory, payload lifetime, read arbitration and HBF.
// Synchronous reset. Exactly one command per cycle. Decoder uses the pre-edge state.
// START captures a per-request probe; access must follow START. Hit means republication.
// INSERT + evict replaces metadata on the same edge (old record is read first).
module kv_front(
 input wire clk, reset,
 input wire valid, start_req, reuse, evict,
 input wire [8:0] slot,
 input wire [31:0] victim_id, parent_new, probe_id,
 input wire new_root, probe_hbm, probe_hbf, parent_hbm, parent_hbf, self_hbf,
 input wire [5:0] threshold,
 output wire ready, output wire [31:0] parent_query,
 output wire [5:0] q,
 // External data engine safeguards the old physical version on valid && ready && evict.
 // Its stage_ready accepts ownership of that version. io requests must respect copy completion.
 output wire stage_valid, input wire stage_ready,
 output wire [31:0] stage_id, output wire [8:0] stage_src, output wire [4:0] stage_dst,
 output wire io_valid, input wire io_ready,
 output wire [4:0] io_slot, output wire [31:0] io_id, input wire done,
 output reg decision_valid, output wire hint_latched
);
 wire [34:0] record;
 wire [34:0] next_record;
 wire [31:0] pid;
 wire root, hit, hint;
 assign {pid,root,hit,hint}=record;
 assign parent_query=pid;
 reg request_hint;
 assign hint_latched=request_hint;
 wire access=valid && ready && !start_req;
 wire candidate=access && !reuse && evict;
 assign next_record=reuse ? (record | 35'd2) : {parent_new,new_root,1'b0,request_hint};
 slot_meta mem(clk,access,slot,next_record,record);

 // Count the reserved elastic output as pending, including during backpressure.
 reg [31:0] tag [0:31];
 reg [31:0] live;
 reg [4:0] head,tail;
 reg [5:0] n;
 reg inflight;
 wire wv;
 wire [31:0] wid;
 wire [31:0] search_key = start_req ? probe_id : pid;
 wire [31:0] match_p,match_d;
 genvar i;
 generate for (i=0;i<32;i=i+1) begin: compare
   assign match_p[i]=live[i] && (tag[i]==search_key);
   assign match_d[i]=live[i] && (tag[i]==victim_id);
 end endgenerate
 wire parent_pending=(|match_p) || (wv && wid==search_key);
 wire duplicate=self_hbf || (|match_d) || (wv && wid==victim_id);
 assign q=n+{5'b0,wv};
 wire can_push=stage_ready && (n<32);
 wire gate_ready;
 assign ready=gate_ready && !reset;
 admission #(.KIND(4)) gate(
   .clk(clk),.reset(reset),.in_valid(candidate),.is_root(root),
   .parent_hbm(parent_hbm),.parent_hbf(parent_hbf),.parent_pending(parent_pending),
   .duplicate(duplicate),.queue_space(q<32),.out_ready(can_push),.block_id(victim_id),
   .hits({1'b0,hit}),.hint(hint),.head(1'b0),.occupancy(q),.threshold(threshold),
   .normal_mask(12'b0),.busy_mask(12'b0),.in_ready(gate_ready),.write_valid(wv),.write_id(wid));
 reg [8:0] src;
 assign stage_src=src;
 assign stage_dst=tail;
 assign stage_valid=wv && !reset;
 assign stage_id=wid;
 wire push=stage_valid && can_push;
 assign io_slot=head;
 assign io_id=tag[head];
 assign io_valid=(n!=0) && !inflight && !reset;
 // Only an acknowledged outstanding write can retire. The external directory
 // commits or drops the block atomically at done. No speculative forwarding to reads.
 wire pop=done && inflight;
 always @(posedge clk) begin
   if(reset) begin
     request_hint<=0; live<=0; n<=0; head<=0; tail<=0; inflight<=0;
     decision_valid<=0; src<=0;
   end else begin
     if(valid && ready && start_req) request_hint<=probe_hbm || probe_hbf || parent_pending;
     decision_valid<=candidate;
     if(candidate) src<=slot;
     if(io_valid && io_ready) inflight<=1;
     if(pop) begin
       inflight<=0; head<=head+1'b1; live[head]<=0;
     end
     if(push) begin
       tag[tail]<=wid; live[tail]<=1; tail<=tail+1'b1;
     end
     case({push,pop})
       2'b10: n<=n+1'b1;
       2'b01: n<=n-1'b1;
       default: n<=n;
     endcase
   end
 end
endmodule

// Asynchronous 1R and synchronous 1W at same address; valid bits live in
// external HBM directory. Never reuse/evict a row before its first insert.
module slot_meta(input wire clk,we,input wire [8:0] addr,input wire [34:0] din,
                 output wire [34:0] dout);
 reg [34:0] rows[0:511];
 assign dout=rows[addr];
 always @(posedge clk) if(we) rows[addr]<=din;
endmodule
