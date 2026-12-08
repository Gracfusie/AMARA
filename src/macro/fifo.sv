module fifo #(
    parameter DATA_WIDTH = 32,
    parameter BUF_WIDTH = 3,
    parameter BUF_SIZE = (1<<BUF_WIDTH),
    parameter I_NUM = 1,
    parameter O_NUM = 1
)(
    input clk,
    input rst,
    input logic wr_en,
    input logic rd_en,
    input logic wr_double, // =0: single write, =1: double write
    input logic [I_NUM*2*DATA_WIDTH-1:0] buf_in,
    output logic [O_NUM*DATA_WIDTH-1:0] buf_out,
    output logic buf_empty,
    output logic buf_full
); 

logic [BUF_WIDTH-1:0] rd_ptr;
logic [BUF_WIDTH-1:0] wr_ptr;

logic [DATA_WIDTH-1:0] buf_mem [BUF_SIZE-1:0];
logic [BUF_WIDTH:0] fifo_counter;

always_comb begin
    buf_empty = (fifo_counter == 0);
    buf_full = (fifo_counter + 2*I_NUM > BUF_SIZE);
end

// Setting FIFO counter value for different situations of read and write operations.
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        fifo_counter <= 0;
    end
    else if ((!buf_full && wr_en)&&(!buf_empty && rd_en)) begin
    // When doing read and write operation simultaneously
        if (!wr_double) begin
            fifo_counter <= fifo_counter + I_NUM - O_NUM;
        end
        else begin
            fifo_counter <= fifo_counter + 2*I_NUM - O_NUM;
        end
    end
    else if (!buf_full && wr_en) begin
    // When doing only write operation
        if (!wr_double) begin
            fifo_counter <= fifo_counter + I_NUM;
        end
        else begin
            fifo_counter <= fifo_counter + 2*I_NUM;
        end
    end
    else if (!buf_empty && rd_en) begin
    // When doing only read operation
        fifo_counter <= fifo_counter - O_NUM;
    end
    else begin
        fifo_counter <= fifo_counter;
    end
end

//--------------------------- read out ---------------------------//
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        buf_out <= 0;
    end
    else begin
        if (rd_en && !buf_empty)
            for (int offset = 0; offset < O_NUM; offset++)
                buf_out[offset*DATA_WIDTH +: DATA_WIDTH] <= buf_mem[rd_ptr + offset[BUF_WIDTH-1:0]];
        else
            buf_out <= 0;
    end
end

//--------------------------- write in ---------------------------//

always_ff @(posedge clk) begin
    if (wr_en && !buf_full) begin
        if (!wr_double) begin
            for (int offset = 0; offset < I_NUM; offset++)
                buf_mem[wr_ptr + offset[BUF_WIDTH-1:0]] <= buf_in[offset*DATA_WIDTH +: DATA_WIDTH];
                // this index means: offset*DATA_WIDTH ~ (offset+1)*DATA_WIDTH-1
        end
        else begin
            for (int offset = 0; offset < 2*I_NUM; offset++)
                buf_mem[wr_ptr + offset[BUF_WIDTH-1:0]] <= buf_in[offset*DATA_WIDTH +: DATA_WIDTH];
        end
    end
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        wr_ptr <= 0;
        rd_ptr <= 0;
    end
    else begin
        if (!buf_full && wr_en) begin
            if (!wr_double) begin
		        wr_ptr <= wr_ptr + I_NUM;
            end
            else begin
                wr_ptr <= wr_ptr + 2*I_NUM;
            end
            // On write operation, Write pointer points to next location
        end
        else begin
			wr_ptr <= wr_ptr;
        end

        if (!buf_empty && rd_en) begin
			rd_ptr <= rd_ptr + O_NUM;
            // On read operation, read pointer points to next location to be read
        end
        else begin 
			rd_ptr <= rd_ptr;
        end
    end
end
endmodule
