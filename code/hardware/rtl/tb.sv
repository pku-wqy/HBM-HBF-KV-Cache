module tb;
    reg clk=0,reset=1,hit,was_hot;
    reg [12:0] slot,tail,limit;
    wire [12:0] count,hit_id,demote_id;
    wire refresh,promote_valid,demote_valid;
    integer i,expected,trial;
    reg move,demote;
    promote dut(clk,reset,hit,was_hot,slot,tail,limit,count,hit_id,demote_id,refresh,promote_valid,demote_valid);
    initial begin
        for(trial=0;trial<4;trial=trial+1) begin
            limit=trial*2048;
            reset=1; #1 clk=1; #1 clk=0; reset=0; expected=0;
            for(i=0;i<16000;i=i+1) begin
                slot=i; tail=i+1;
                hit=(i%5!=0); was_hot=(i%3==0 && expected!=0);
                move=hit && !was_hot && limit>0;
                demote=move && expected==limit;
                if(move && !demote) expected=expected+1;
                #1 clk=1; #1 clk=0;
                if(count!==expected || promote_valid!==move || demote_valid!==demote ||
                   refresh!==(hit && was_hot) || hit_id!==slot || demote_id!==tail) $fatal;
            end
        end
        $display("PASS 64000 cycles");
    end
endmodule
