// KIND 0 Always, 1 original ELAR-Q, 2 PAA+dual, 3 PAA+dual+Q20, 4 PAA+dual+Hit/Hint.
module admission #(parameter KIND=4)(
    input wire clk, reset, in_valid, is_root, parent_hbm, parent_hbf, parent_pending,
    input wire duplicate, queue_space, out_ready,
    input wire [31:0] block_id,
    input wire [1:0] hits,
    input wire hint, head,
    input wire [5:0] occupancy, threshold,
    input wire [11:0] normal_mask, busy_mask,
    output wire in_ready,
    output reg write_valid,
    output reg [31:0] write_id
);
    // KIND 4 takes a one-bit hit flag on hits[0]. Other features come from the directory.
    wire parent_ok = KIND < 2 || is_root || parent_hbm || parent_hbf || parent_pending;
    wire [1:0] hit_class = hits[1] ? 2 : hits;
    wire [3:0] address = {hit_class,hint,head};
    wire high = occupancy >= (KIND==1 ? 16 : 20);
    wire q_keep = high ? busy_mask[address] : normal_mask[address];
    wire keep = KIND==4 ? (hits[0] || hint || occupancy < threshold) :
                (KIND==1 || KIND==3) ? q_keep : 1'b1;
    assign in_ready = !write_valid || out_ready;
    always @(posedge clk) begin
        if (reset) begin
            write_valid <= 0;
            write_id <= 0;
        end else if (in_ready) begin
            write_valid <= in_valid && parent_ok && keep && !duplicate && queue_space;
            write_id <= block_id;
        end
    end
endmodule
