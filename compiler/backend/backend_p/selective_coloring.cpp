// Reads n, blocks, then (initial phase, owner, degree, neighbors...) for each vertex.
#include <algorithm>
#include <array>
#include <cmath>
#include <iostream>
#include <numeric>
#include <random>
#include <set>
#include <stdexcept>
#include <vector>
// Estimate phase completion by scheduling owner results, then serving each
// receiver in arrival order. All times use quarter-cycle units.
static void refine_arrivals(std::vector<int>& color, int phases, int blocks,
        const std::vector<std::vector<int>>& adj, const std::vector<int>& owner,
        const std::vector<std::vector<int>>& destinations, const std::vector<int>& bank,
        std::mt19937& rng, int rounds) {
    std::vector<std::set<std::pair<int,int>>> jobs(phases);
    std::vector<int> order(color.size());
    std::iota(order.begin(),order.end(),0);
    auto key = [&](int v) { return std::make_pair(-int(adj[v].size()),v); };
    for(int v:order) jobs[color[v]].insert(key(v));
    auto score = [&](int c) {
        std::vector<std::array<int,4>> lanes(blocks);
        std::vector<std::pair<int,int>> arrivals;
        int finish = 0;
        for(auto [neg_degree,v]:jobs[c]) {
            auto& l = lanes[owner[v]];
            auto slot = std::min_element(l.begin(),l.end());
            *slot += 6*(1-neg_degree); // issue plus local operand stalls
            finish = std::max(finish,*slot);
            if(bank[v]>=0) arrivals.emplace_back(*slot,v);
        }
        std::sort(arrivals.begin(),arrivals.end());
        std::array<int,16> next{};
        for(auto& [t,v]:arrivals) {
            t=std::max(t,next[bank[v]]);
            next[bank[v]]=t+16; // approximate sustained owner admission interval
        }
        std::sort(arrivals.begin(),arrivals.end());
        std::vector<int> rx(blocks);
        for(auto [t,v]:arrivals) for(int b:destinations[v])
            rx[b]=std::max(rx[b],t)+4;
        long sum=0;
        for(int t:rx){finish=std::max(finish,t);sum+=t;}
        return 8L*blocks*finish+sum;
    };
    std::vector<long> cost(phases);
    for(int c=0;c<phases;c++) cost[c]=score(c);
    for(int pass=0;pass<rounds;pass++){
        std::shuffle(order.begin(),order.end(),rng);
        int moves=0;
        for(int v:order) {
            int old=color[v], best=old;
            std::vector<bool> forbidden(phases);
            for(int u:adj[v]) forbidden[color[u]]=true;
            forbidden[old]=true;
            if(std::all_of(forbidden.begin(),forbidden.end(),[](bool x){return x;})) continue;
            jobs[old].erase(key(v));
            long removed=score(old)-cost[old], best_delta=0, updated=0;
            for(int c=0;c<phases;c++) if(!forbidden[c]){
                jobs[c].insert(key(v));
                long result=score(c), delta=removed+result-cost[c];
                jobs[c].erase(key(v));
                if(delta<best_delta){best_delta=delta;best=c;updated=result;}
            }
            jobs[best].insert(key(v));
            if(best!=old){cost[old]+=removed;cost[best]=updated;color[v]=best;moves++;}
        }
        if(!moves) break;
    }
}

using namespace std;
void selective_refine(vector<int>& color, const vector<int>& owner,
                      const vector<vector<int>>& adj, int blocks) {
    const int target = 2, passes = 20, n = color.size();
    mt19937 rng(233);
    vector<int> order(n), bank(n,-1);
    vector<vector<int>> destinations(n);
    int phases = *max_element(color.begin(),color.end())+1, shared=0;
    for(int v=0;v<n;v++){
        set<int> dest;
        for(int u:adj[v]) if(owner[u]!=owner[v]) dest.insert(owner[u]);
        destinations[v].assign(dest.begin(),dest.end());
        if(!dest.empty()) bank[v]=shared++%16;
    }
    iota(order.begin(),order.end(),0);
    // Eliminate the smallest class. Retain the smaller palette only if every
    // evicted vertex can be reassigned while preserving all edge constraints.
    while(phases>target){
        int k=phases-1;
        vector<int> freq(phases);
        for(int c:color) freq[c]++;
        int drop=min_element(freq.begin(),freq.end())-freq.begin();
        bool solved=false;
        // Partial coloring search: insert an uncolored vertex and evict its
        // conflicting neighbors. Keep a tabu tenure on the evicted assignments.
        for(int attempt=0;attempt<4 && !solved;attempt++){
            auto trial=color;
            vector<vector<int>> cnt(n,vector<int>(k)), tabu=cnt;
            set<int> uncolored;
            for(int v:order){
                int c=trial[v];
                trial[v]=c==drop?-1:c-(c>drop);
                if(trial[v]<0) uncolored.insert(v);
                else for(int u:adj[v]) cnt[u][trial[v]]++;
            }
            int record=uncolored.size();
            for(int step=1;step<=100000 && !uncolored.empty();step++){
                int best=n+1, move=-1, dest=-1, ties=0;
                for(int v:uncolored) for(int c=0;c<k;c++){
                    int cost=cnt[v][c];
                    if(tabu[v][c]>step && int(uncolored.size())+cost-1>=record) continue;
                    if(cost<best){best=cost;ties=0;}
                    if(cost==best && rng()%++ties==0){move=v;dest=c;}
                }
                if(move<0) continue;
                int tenure=step+1+rng()%15+int(0.9*uncolored.size());
                for(int u:adj[move]) if(trial[u]==dest){
                    tabu[u][dest]=tenure;
                    uncolored.insert(u);trial[u]=-1;
                    for(int w:adj[u]) cnt[w][dest]--;
                }
                trial[move]=dest; uncolored.erase(move);
                for(int u:adj[move]) cnt[u][dest]++;
                record=min(record,int(uncolored.size()));
            }
            if(uncolored.empty()){color=trial;phases=k;solved=true;}
            // A restart is worthwhile only if this attempt nearly completed.
            else if(record>max(1,n/100)) break;
        }
        if(!solved) break;
    }
    // A phase is limited by its busiest receiver, source bank, or owner block.
    // Balance resource demand relative to phase size, allowing unequal phase sizes.
    int width=2*blocks+16;
    vector<vector<double>> load(phases,vector<double>(width));
    vector<vector<pair<int,double>>> demands(n);
    for(int v:order){
        for(int b:destinations[v]) demands[v].push_back({b,1});
        if(bank[v]>=0) demands[v].push_back({blocks+bank[v],6});
        demands[v].push_back({blocks+16+owner[v],(adj[v].size()+1)*0.32});
        for(auto [r,w]:demands[v]) load[color[v]][r]+=w;
    }
    auto score=[&](int c){
        double peak=0, square=0;
        for(double x:load[c]){peak=max(peak,x);square+=x*x;}
        return peak+0.00015*square;
    };
    vector<double> costs(phases);
    for(int c=0;c<phases;c++) costs[c]=score(c);
    for(int round=0;round<passes;round++){
        shuffle(order.begin(),order.end(),rng);
        int moves=0;
        for(int v:order){
            int old=color[v], best=old;
            vector<bool> forbidden(phases);
            for(int u:adj[v]) forbidden[color[u]]=true;
            for(auto [r,w]:demands[v]) load[old][r]-=w;
            double removed=score(old)-costs[old], bestDelta=-1e-8;
            for(int c=0;c<phases;c++) if(c!=old && !forbidden[c]){
                for(auto [r,w]:demands[v]) load[c][r]+=w;
                double delta=removed+score(c)-costs[c];
                for(auto [r,w]:demands[v]) load[c][r]-=w;
                if(delta<bestDelta){bestDelta=delta;best=c;}
            }
            for(auto [r,w]:demands[v]) load[best][r]+=w;
            if(best!=old){color[v]=best;costs[old]=score(old);costs[best]=score(best);moves++;}
        }
        if(!moves) break;
    }
    refine_arrivals(color, phases, blocks, adj, owner, destinations, bank, rng, 12);
    for(int v=0;v<n;v++) for(int u:adj[v])
        if(color[u]==color[v]) throw runtime_error("Invalid refined coloring");
}

#ifndef AMARA_LINKED_SOLVER
int main() {
    int n, blocks;
    if (!(cin >> n >> blocks) || n <= 0 || blocks <= 0) return 1;
    vector<int> color(n), owner(n);
    vector<vector<int>> adj(n);
    for (int i=0; i<n; ++i) {
        int degree;
        if (!(cin >> color[i] >> owner[i] >> degree) || degree < 0) return 1;
        adj[i].resize(degree);
        for (int& u : adj[i]) if (!(cin >> u) || u<0 || u>=n) return 1;
    }
    selective_refine(color, owner, adj, blocks);
    for (int c : color) cout << c << '\n';
}
#endif
