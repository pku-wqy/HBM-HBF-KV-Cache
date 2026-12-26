module test_gate;
reg clk=0,reset=1,root,hbm,hbf,pending,dup,go=1,hint,head;
reg [1:0] hits;
reg [5:0] q;
reg [11:0] normal,busy;
wire [4:0] valid,ready;
wire [31:0] id[0:4];
integer i,j,a,k;
reg common,reachable;
reg [4:0] expected;
genvar g;
generate for(g=0;g<5;g=g+1) begin: gates
    admission #(.KIND(g)) dut(clk,reset,1'b1,root,hbm,hbf,pending,dup,q<32,go,
         i,(g==4 ? {1'b0,|hits}:hits),hint,head,q,6'd21,normal,busy,ready[g],valid[g],id[g]);
end endgenerate
initial begin
  #1 clk=1; #1 clk=0; reset=0;
  for(i=0;i<1024;i=i+1) for(j=0;j<=32;j=j+1) begin
    {root,hbm,hbf,pending,dup,hits,hint,head}=i;
    q=j;
    normal=i<512?12'hfff:12'hffc;
    busy=i<512?12'h0c8:12'hff8;
    common=!dup && j<32;
    reachable=common && (root||hbm||hbf||pending);
    a=(hits==3?2:hits)*4+hint*2+head;
    expected[0]=common;
    expected[1]=common && (j<16 ? normal[a] : busy[a]);
    expected[2]=reachable;
    expected[3]=reachable && (j<20 ? normal[a] : busy[a]);
    expected[4]=reachable && (hits!=0 || hint || j<21);
    #1 clk=1; #1 clk=0;
    if(valid!==expected) $fatal;
    for(k=0;k<5;k=k+1) if(id[k]!==i) $fatal;
  end
  dup=0; q=0; #1 clk=1; #1 clk=0;
  go=0; dup=1; #1 clk=1; #1 clk=0;
  if(ready!==0 || valid!==5'b11111) $fatal;
  $display("PASS five gates x 33792 cases plus stall");
end
endmodule
