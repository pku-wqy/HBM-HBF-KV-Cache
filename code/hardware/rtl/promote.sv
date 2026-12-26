module promote(
    input wire clk, reset, read_hit, protected_hit,
    input wire [12:0] hit_slot, oldest_protected, limit,
    output reg [12:0] occupancy, hit_id, demote_id,
    output reg refresh, promote_valid, demote_valid
);
    // One committed HBF read per cycle. Configure the limit before reset release.
    // The directory supplies the current class and LRU tail, including bypass.
    wire move = read_hit && !protected_hit && limit != 0;
    always @(posedge clk) begin
        if (reset) begin
            occupancy <= 0;
            refresh <= 0;
            promote_valid <= 0;
            demote_valid <= 0;
            hit_id <= 0;
            demote_id <= 0;
        end else begin
            refresh <= read_hit && protected_hit;
            promote_valid <= move;
            demote_valid <= move && occupancy >= limit;
            hit_id <= hit_slot;
            demote_id <= oldest_protected;
            if (move && occupancy < limit)
                occupancy <= occupancy + 1;
        end
    end
endmodule
