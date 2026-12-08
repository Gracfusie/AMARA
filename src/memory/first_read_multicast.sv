// First-read-triggered multicast. GL remains the backing label store.
// One physical asynchronous GL read per bank/cycle, SLOTS finite records/bank,
// one RX enqueue and one shared-SRAM write requester per block/cycle.
module first_read_multicast #(
    parameter B=4, U=4, AW=12, LAW=12, BANKS=16, SLOTS=4, RXDEPTH=4
`ifndef SYNTHESIS
    ,
    parameter string INIT_FILE_PREFIX="../hex/"
`endif
) (
`ifdef AMARA_ASIC
    input logic [74:0] mem_load,
`endif
    input logic clk, rst,
    input logic [15:0] phase,
    input logic [B*U-1:0] miss_req,
    input logic [B*U-1:0][AW-1:0] miss_addr,
    output logic [B*U-1:0] miss_done,
    output logic [B*U-1:0] gl_req,
    output logic [B*U-1:0][AW-1:0] gl_addr,
    input logic [B*U-1:0] gl_grant,
    input logic [B*U-1:0][7:0] gl_data,
    input logic [B*U-1:0] owner_commit,
    input logic [B*U-1:0][AW-1:0] owner_addr,
    output logic [B-1:0] rx_valid,
    output logic [B-1:0][LAW-1:0] rx_addr,
    output logic [B-1:0][37:0] rx_data,
    input logic [B-1:0] rx_commit,
    input logic [B*U-1:0] owner_req,
    input logic [B*U-1:0][7:0] owner_data,
    output logic [B*U-1:0] owner_ready,
    output logic idle
);
localparam ENTRIES=1<<AW;
localparam RECORDS=BANKS*SLOTS;
localparam RIDW=(RECORDS>1)?$clog2(RECORDS):1;
`ifndef AMARA_ASIC
logic completed [0:ENTRIES-1];
logic busy [0:ENTRIES-1];
logic [RIDW-1:0] record_for_gid [0:ENTRIES-1];
logic version [0:ENTRIES-1];
logic [B-1:0] subscribers [0:ENTRIES-1];
logic [15:0] owner_phase [0:ENTRIES-1];
logic [LAW:0] reverse_map [0:B*ENTRIES-1];
`endif
logic active [0:RECORDS-1];
logic [AW-1:0] gid [0:RECORDS-1];
logic [37:0] payload [0:RECORDS-1];
logic [B-1:0] unsent [0:RECORDS-1], pending [0:RECORDS-1];
integer bank_rr [0:BANKS-1], dest_rr [0:B-1];
integer free_record [0:BANKS-1], selected_client [0:BANKS-1];
integer send_record [0:B-1];
logic send_fire [0:B-1], pop_fire [0:B-1];
integer rx_head [0:B-1], rx_tail [0:B-1], rx_count [0:B-1];
logic [LAW-1:0] q_addr [0:B-1][0:RXDEPTH-1];
logic [37:0] q_data [0:B-1][0:RXDEPTH-1];
integer q_record [0:B-1][0:RXDEPTH-1];
logic [AW-1:0] q_gid [0:B-1][0:RXDEPTH-1];
`ifndef SYNTHESIS
integer q_generation [0:B-1][0:RXDEPTH-1];
`endif
longint unsigned reads, deliveries, commits, source_wait, rx_wait;
integer high_water;
`ifndef SYNTHESIS
integer generation [0:ENTRIES-1], last_read_generation [0:ENTRIES-1];
`ifndef VERILATOR
import "DPI-C" function void c_mc_commit(input int block_id, local_addr,
    global_id, label, version_bit, owner_generation);
import "DPI-C" function void c_mc_read(input int global_id, owner_generation);
`endif
`endif

`ifndef SYNTHESIS
initial begin
    if (BANKS > B*U || (BANKS & (BANKS-1)) != 0 || SLOTS < 1 || RXDEPTH < 1)
        $fatal(1,"invalid multicast geometry");
    $readmemh({INIT_FILE_PREFIX,"mc_subscribers.hex"},subscribers);
    $readmemh({INIT_FILE_PREFIX,"mc_owner_phase.hex"},owner_phase);
    for (integer b=0;b<B;b=b+1)
        $readmemh($sformatf("%smc_reverse_%0d.hex",INIT_FILE_PREFIX,b),
            reverse_map,b*ENTRIES,(b+1)*ENTRIES-1);
end
`endif

// ASIC tables are banked on the same low GID bits as publication arbitration.
`ifdef AMARA_ASIC
localparam BANK_BITS=$clog2(BANKS);
wire [BANKS-1:0][B-1:0] route_mask;
wire [BANKS-1:0][15:0] route_phase;
wire [B-1:0][LAW:0] route_reverse;
wire [BANKS-1:0] previous_version;
wire [B*U-1:0] already_published, owner_in_flight, miss_in_flight, miss_pending;
wire [BANKS-1:0][B*U-1:0] seen_in_bank;
for (genvar bank=0;bank<BANKS;bank++) begin : gen_route_bank
    wire [AW-1:0] address=owner_addr[selected_client[bank]];
    wire [AW-BANK_BITS-1:0] row=address[AW-1:BANK_BITS];
    wire load_bank=mem_load[74] && mem_load[38+:BANK_BITS]==bank;
    amara_sram_1r1w #(.AW(AW-BANK_BITS),.DW(B)) subscribers_mem (
        .clk(clk),.we(load_bank && mem_load[73:70]==6),.wa(mem_load[38+BANK_BITS+:AW-BANK_BITS]),
        .wd(mem_load[0+:B]),.ra(row),.rd(route_mask[bank]));
    amara_sram_1r1w #(.AW(AW-BANK_BITS),.DW(16)) phase_mem (
        .clk(clk),.we(load_bank && mem_load[73:70]==7),.wa(mem_load[38+BANK_BITS+:AW-BANK_BITS]),
        .wd(mem_load[15:0]),.ra(row),.rd(route_phase[bank]));

    // One accepted publication per bank. These small, resettable multi-read
    // bitmaps support all miss lanes simultaneously without copying SRAM.
    wire [B*U-1:0][AW-BANK_BITS-1:0] lookup_row;
    for (genvar c=0;c<B*U;c++)
        assign lookup_row[c]=miss_addr[c][AW-1:BANK_BITS];
`ifdef AMARA_SRAM_HISTORY
    amara_sram_history_bank
`else
    amara_history_bank
`endif
        #(.AW(AW-BANK_BITS),.READERS(B*U)) history (
        .clk(clk),.rst(rst),.publish(selected_client[bank]>=0 && free_record[bank]>=0),
        .row(row),.lookup(lookup_row),.seen(seen_in_bank[bank]),.version(previous_version[bank]));
end
for (genvar c=0;c<B*U;c++) begin : gen_state_lookup
    wire [BANKS-1:0] seen;
    wire [RECORDS-1:0] owner_hit,miss_hit,subscriber_hit;
    for (genvar k=0;k<BANKS;k++) assign seen[k]=seen_in_bank[k][c];
    for (genvar r=0;r<RECORDS;r++) begin
        assign owner_hit[r]=active[r] && gid[r]==owner_addr[c];
        assign miss_hit[r]=active[r] && gid[r]==miss_addr[c];
        assign subscriber_hit[r]=miss_hit[r] && pending[r][c/U];
    end
    assign already_published[c]=seen[miss_addr[c][BANK_BITS-1:0]];
    assign owner_in_flight[c]=|owner_hit;
    assign miss_in_flight[c]=|miss_hit;
    assign miss_pending[c]=|subscriber_hit;
end
for (genvar dest=0;dest<B;dest++) begin : gen_reverse_table
    wire [AW-1:0] address=gid[send_record[dest]];
    amara_sram_1r1w #(.AW(AW),.DW(LAW+1)) reverse_mem (
        .clk(clk),.we(mem_load[74] && mem_load[73:70]==8 && mem_load[69:64]==dest),
        .wa(mem_load[38+:AW]),.wd(mem_load[0+:LAW+1]),.ra(address),.rd(route_reverse[dest]));
end
`endif

always_comb begin
    gl_req='0; gl_addr='0; miss_done='0; owner_ready='0;
    idle=1'b1;
    for (integer c=0;c<B*U;c=c+1)
`ifdef AMARA_ASIC
        miss_done[c]=miss_req[c] && (miss_in_flight[c] ? !miss_pending[c] : already_published[c]);
`else
        miss_done[c]=miss_req[c] && (completed[miss_addr[c]] ||
            (busy[miss_addr[c]] && !pending[record_for_gid[miss_addr[c]]][c/U]));
`endif
    for (integer bank=0;bank<BANKS;bank=bank+1) begin
        free_record[bank]=-1;
        selected_client[bank]=-1;
        for (integer s=0;s<SLOTS;s=s+1)
            if (!active[bank*SLOTS+s] && free_record[bank]<0)
                free_record[bank]=bank*SLOTS+s;
`ifdef AMARA_ASIC
        // Fixed-index priority encoders implement the circular scan starting at bank_rr.
        begin
            integer wrap;
            wrap=-1;
            for (integer c=B*U-1;c>=0;c=c-1)
                if (owner_req[c] && (owner_addr[c]%BANKS)==bank && !owner_in_flight[c]) begin
                    wrap=c;
                    if (c>=bank_rr[bank]) selected_client[bank]=c;
                end
            if (selected_client[bank]<0) selected_client[bank]=wrap;
        end
`else
        for (integer offset=0;offset<B*U;offset=offset+1) begin
            // Round-robin arbitration of distinct/still-unfetched requests.
            if (owner_req[(bank_rr[bank]+offset)%(B*U)] &&
                (owner_addr[(bank_rr[bank]+offset)%(B*U)]%BANKS)==bank &&
                !busy[owner_addr[(bank_rr[bank]+offset)%(B*U)]] && selected_client[bank]<0)
                selected_client[bank]=(bank_rr[bank]+offset)%(B*U);
        end
`endif
        if (free_record[bank]>=0 && selected_client[bank]>=0) begin
            owner_ready[selected_client[bank]]=1'b1;
        end
    end
    rx_valid='0; rx_addr='0; rx_data='0;
    for (integer b=0;b<B;b=b+1) begin
        rx_valid[b]=(rx_count[b]!=0);
        rx_addr[b]=q_addr[b][rx_head[b]];
        rx_data[b]=q_data[b][rx_head[b]];
        pop_fire[b]=rx_valid[b] && rx_commit[b];
        send_record[b]=-1;
`ifdef AMARA_ASIC
        begin
            integer wrap;
            wrap=-1;
            for (integer r=RECORDS-1;r>=0;r=r-1)
                if (active[r] && unsent[r][b]) begin
                    wrap=r;
                    if (r>=dest_rr[b]) send_record[b]=r;
                end
            if (send_record[b]<0) send_record[b]=wrap;
        end
`else
        for (integer offset=0;offset<RECORDS;offset=offset+1)
            if (active[(dest_rr[b]+offset)%RECORDS] &&
                unsent[(dest_rr[b]+offset)%RECORDS][b] && send_record[b]<0)
                send_record[b]=(dest_rr[b]+offset)%RECORDS;
`endif
        send_fire[b]=(send_record[b]>=0) &&
            ((rx_count[b]<RXDEPTH) || pop_fire[b]);
        if (rx_count[b]!=0 || send_fire[b]) idle=1'b0;
    end
    for (integer r=0;r<RECORDS;r=r+1)
        if (active[r]) idle=1'b0;
    if (|owner_req) idle=1'b0; // Publisher includes all waiting owners.
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        reads<=0; deliveries<=0; commits<=0; source_wait<=0; rx_wait<=0;
        high_water<=0;
`ifndef AMARA_ASIC
        for (integer a=0;a<ENTRIES;a=a+1) begin
            completed[a]<=0; busy[a]<=0; version[a]<=0; record_for_gid[a]<='0;
`ifndef SYNTHESIS
            generation[a]<=0; last_read_generation[a]<=-1;
`endif
        end
`endif
        for (integer r=0;r<RECORDS;r=r+1) begin
            active[r]<=0; gid[r]<='0; payload[r]<='0;
            unsent[r]<='0; pending[r]<='0;
        end
        for (integer bank=0;bank<BANKS;bank=bank+1) bank_rr[bank]<=0;
        for (integer b=0;b<B;b=b+1) begin
            dest_rr[b]<=0; rx_head[b]<=0; rx_tail[b]<=0; rx_count[b]<=0;
            for (integer k=0;k<RXDEPTH;k=k+1) begin
                q_addr[b][k]<='0; q_data[b][k]<='0; q_record[b][k]<=0;
            end
        end
    end else begin
        integer nread, nsend, ncommit, nsrcwait, nrxwait, water;
        nread=0; nsend=0; ncommit=0; nsrcwait=0; nrxwait=0; water=high_water;
`ifndef AMARA_ASIC
        for (integer c=0;c<B*U;c=c+1) if (owner_commit[c]) begin
`ifndef SYNTHESIS
            if (busy[owner_addr[c]]) $fatal(1,"owner changed before multicast drained");
            generation[owner_addr[c]]<=generation[owner_addr[c]]+1;
`endif
            version[owner_addr[c]]<=~version[owner_addr[c]];
            completed[owner_addr[c]]<=0;
        end
`endif
        for (integer r=0;r<RECORDS;r=r+1)
            if (active[r] && unsent[r]=='0) begin
                active[r]<=0;
`ifndef AMARA_ASIC
                busy[gid[r]]<=0;
                completed[gid[r]]<=1;
`endif
            end
        for (integer bank=0;bank<BANKS;bank=bank+1) begin
            if (selected_client[bank]>=0 && free_record[bank]<0) nsrcwait=nsrcwait+1;
            if (selected_client[bank]>=0 && owner_ready[selected_client[bank]]) begin
                integer r,a;
                r=free_record[bank]; a=owner_addr[selected_client[bank]];
`ifndef SYNTHESIS
                if (last_read_generation[a]==generation[a]+1)
                    $fatal(1,"duplicate physical GL read gid=%0d generation=%0d",a,generation[a]);
                if (subscribers[a]=='0) $fatal(1,"no subscribers for requested gid=%0d",a);
                last_read_generation[a]<=generation[a]+1;
`ifndef VERILATOR
                c_mc_read(a,generation[a]+1);
`endif
                if ($test$plusargs("MC_TRACE"))
                    $display("[MC READ] cycle=%0d phase=%0d gid=%0d generation=%0d",
                        int'($stime/10),phase,a,generation[a]);
`endif
                active[r]<=1;
                gid[r]<=a;
`ifdef AMARA_ASIC
                payload[r]<={owner_data[selected_client[bank]],1'b1,route_phase[bank],a[AW-1:0],~previous_version[bank]};
                unsent[r]<=route_mask[bank]; pending[r]<=route_mask[bank];
`else
                payload[r]<={owner_data[selected_client[bank]],1'b1,owner_phase[a],a[AW-1:0],~version[a]};
                unsent[r]<=subscribers[a]; pending[r]<=subscribers[a];
                busy[a]<=1;
                record_for_gid[a]<=r[RIDW-1:0];
`endif
                bank_rr[bank]<=(selected_client[bank]+1)%(B*U);
                nread=nread+1;
            end
        end
        for (integer b=0;b<B;b=b+1) begin
            if (send_record[b]>=0 && !send_fire[b]) nrxwait=nrxwait+1;
            if (send_fire[b]) begin
                integer r,a;
                r=send_record[b]; a=gid[r];
`ifdef AMARA_ASIC
                q_addr[b][rx_tail[b]]<=route_reverse[b][LAW-1:0];
`else
                if (!reverse_map[b*ENTRIES+a][LAW])
                    $fatal(1,"missing multicast reverse address");
                q_addr[b][rx_tail[b]]<=reverse_map[b*ENTRIES+a][LAW-1:0];
`endif
                q_data[b][rx_tail[b]]<=payload[r];
                q_record[b][rx_tail[b]]<=r;
                q_gid[b][rx_tail[b]]<=a;
`ifndef SYNTHESIS
                q_generation[b][rx_tail[b]]<=generation[a];
`endif
                rx_tail[b]<=(rx_tail[b]+1)%RXDEPTH;
                unsent[r][b]<=0;
                dest_rr[b]<=(r+1)%RECORDS;
                nsend=nsend+1;
            end
            if (pop_fire[b]) begin
                integer r;
                r=q_record[b][rx_head[b]];
                // Record was released at enqueue; RX owns the message.
                rx_head[b]<=(rx_head[b]+1)%RXDEPTH;
                ncommit=ncommit+1;
`ifndef SYNTHESIS
`ifndef VERILATOR
                c_mc_commit(b,rx_addr[b],int'(q_gid[b][rx_head[b]]),int'(rx_data[b][37:30]),
                    int'(rx_data[b][0]),q_generation[b][rx_head[b]]);
`endif
`endif
            end
            rx_count[b]<=rx_count[b]+int'(send_fire[b])-int'(pop_fire[b]);
            if (rx_count[b]+int'(send_fire[b])-int'(pop_fire[b])>water)
                water=rx_count[b]+int'(send_fire[b])-int'(pop_fire[b]);
        end
        high_water<=water;
        reads<=reads+nread; deliveries<=deliveries+nsend; commits<=commits+ncommit;
        source_wait<=source_wait+nsrcwait; rx_wait<=rx_wait+nrxwait;
    end
end
`ifndef SYNTHESIS
final $display("[MC Summary] publications=%0d deliveries=%0d commits=%0d record_full_wait=%0d rx_full_wait=%0d rx_high_water=%0d idle=%0d",
    reads,deliveries,commits,source_wait,rx_wait,high_water,idle);
`endif

`ifndef SYNTHESIS
// All latency timestamps count clock edges. request->grant includes the
// successful edge (one for zero arbitration wait); grant->commit is a delta.
longint unsigned prof_clock,prof_gl_events,prof_gl_sum,prof_gl_blocked;
longint unsigned prof_miss_events,prof_miss_sum,prof_slot_cycles,prof_route_cycles,prof_sram_cycles;
longint unsigned prof_delivery_events,prof_fanout_sum,prof_queue_sum;
integer prof_gl_age[0:BANKS-1],prof_miss_age[0:B*U-1];
integer prof_gl_max,prof_miss_max,prof_fanout_max,prof_queue_max;
longint unsigned prof_birth[0:RECORDS-1],prof_enqueued[0:B-1][0:RXDEPTH-1],prof_q_birth[0:B-1][0:RXDEPTH-1];
integer prof_miss_hist[0:15],prof_gl_hist[0:15],prof_fanout_hist[0:15],prof_queue_hist[0:15];
always @(posedge clk) begin
    if (rst) begin
        prof_clock=0;prof_gl_events=0;prof_gl_sum=0;prof_gl_blocked=0;
        prof_miss_events=0;prof_miss_sum=0;prof_slot_cycles=0;prof_route_cycles=0;prof_sram_cycles=0;
        prof_delivery_events=0;prof_fanout_sum=0;prof_queue_sum=0;
        prof_gl_max=0;prof_miss_max=0;prof_fanout_max=0;prof_queue_max=0;
        for(integer k=0;k<16;k++) begin
            prof_miss_hist[k]=0;prof_gl_hist[k]=0;prof_fanout_hist[k]=0;prof_queue_hist[k]=0;
        end
        for(integer k=0;k<BANKS;k++) prof_gl_age[k]=0;
        for(integer k=0;k<B*U;k++) prof_miss_age[k]=0;
    end else begin
        prof_clock++;
        for(integer bank=0;bank<BANKS;bank++) begin
            if(selected_client[bank]>=0) begin
                prof_gl_age[bank]++;
                if(!owner_ready[selected_client[bank]]) prof_gl_blocked++;
                else begin
                    integer age;
                    age=prof_gl_age[bank];prof_gl_events++;prof_gl_sum+=age;
                    if(age>prof_gl_max) prof_gl_max=age;
                    prof_gl_hist[(age<16)?age:15]++;
                    prof_birth[free_record[bank]]=prof_clock;
                    prof_gl_age[bank]=0;
                end
            end else prof_gl_age[bank]=0;
        end
        for(integer c=0;c<B*U;c++) begin
            if(miss_req[c]) begin
                integer a,r;
                a=miss_addr[c];prof_miss_age[c]++;
                if(miss_done[c]) begin
                    integer age;
                    age=prof_miss_age[c];prof_miss_events++;prof_miss_sum+=age;
                    if(age>prof_miss_max) prof_miss_max=age;
                    prof_miss_hist[(age<16)?age:15]++;prof_miss_age[c]=0;
                end else if(!busy[a]) prof_slot_cycles++;
                else begin
                    r=record_for_gid[a];
                    if(unsent[r][c/U]) prof_route_cycles++;
                    else prof_sram_cycles++;
                end
            end else if(prof_miss_age[c]!=0) begin
                integer age;
                age=prof_miss_age[c];prof_miss_events++;prof_miss_sum+=age;
                if(age>prof_miss_max) prof_miss_max=age;
                prof_miss_hist[(age<16)?age:15]++;prof_miss_age[c]=0;
            end
        end
        for(integer b=0;b<B;b++) begin
            // Consume before overwriting a full queue's simultaneously freed slot.
            if(pop_fire[b]) begin
                integer r,fanout,queue;
                r=q_record[b][rx_head[b]];
                fanout=int'(prof_clock-prof_q_birth[b][rx_head[b]]);
                queue=int'(prof_clock-prof_enqueued[b][rx_head[b]]);
                prof_delivery_events++;prof_fanout_sum+=fanout;prof_queue_sum+=queue;
                if(fanout>prof_fanout_max) prof_fanout_max=fanout;
                if(queue>prof_queue_max) prof_queue_max=queue;
                prof_fanout_hist[(fanout<16)?fanout:15]++;
                prof_queue_hist[(queue<16)?queue:15]++;
            end
            if(send_fire[b]) begin prof_enqueued[b][rx_tail[b]]=prof_clock;prof_q_birth[b][rx_tail[b]]=prof_birth[send_record[b]];end
        end
    end
end
final begin
    $display("[MC Profile] publish_events=%0d publish_latency_sum=%0d publish_latency_max=%0d publish_blocked=%0d miss_events=%0d miss_latency_sum=%0d miss_latency_max=%0d pre_record_client_cycles=%0d route_client_cycles=%0d sram_client_cycles=%0d deliveries=%0d grant_commit_sum=%0d grant_commit_max=%0d queue_commit_sum=%0d queue_commit_max=%0d",
        prof_gl_events,prof_gl_sum,prof_gl_max,prof_gl_blocked,prof_miss_events,prof_miss_sum,prof_miss_max,
        prof_slot_cycles,prof_route_cycles,prof_sram_cycles,prof_delivery_events,prof_fanout_sum,prof_fanout_max,prof_queue_sum,prof_queue_max);
    for(integer k=0;k<16;k++)
        $display("[MC Histogram] bin=%0d gl=%0d miss=%0d grant_commit=%0d queue_commit=%0d",k,prof_gl_hist[k],prof_miss_hist[k],prof_fanout_hist[k],prof_queue_hist[k]);
end
`endif
endmodule
