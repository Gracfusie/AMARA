// Persistent Monte Carlo collection engine. Its wall time is NOT the GPU baseline rate.
#include "model.cuh"
#include "noise.h"
#include <cuda_runtime.h>
#include <curand_kernel.h>
#include <iostream>
#include <chrono>
#define CHECK(x) do { auto e=(x); if(e!=cudaSuccess) throw std::runtime_error(cudaGetErrorString(e)); } while(0)
using RNG=curandStatePhilox4_32_10_t;
template<class T> T* upload(const std::vector<T>& a){T* p=nullptr;if(a.size()){CHECK(cudaMalloc(&p,a.size()*sizeof(T)));CHECK(cudaMemcpy(p,a.data(),a.size()*sizeof(T),cudaMemcpyHostToDevice));}return p;}
__device__ int mixed(int e,int g,int c){int x=e+(((g-e)*c+32)>>6);return ((x+32768)&65535)-32768;}
__device__ int choice(View m,int* s,int v,RNG& rng,float t,bool amara,bool maximize){
    int k=m.labels[v];float scores[32];
    if(m.factors[m.offsets[v]].type==1){
        // Unit Potts: degree minus neighbor-label histogram is exactly the
        // candidate score, without rescanning the same factors for every label.
        int degree=m.offsets[v+1]-m.offsets[v];
        for(int l=0;l<k;l++)scores[l]=degree;
        for(int j=m.offsets[v];j<m.offsets[v+1];j++){
            Factor f=m.factors[j];int a=m.args[f.start],b=m.args[f.start+1];
            int other=a==v?b:a;scores[s[other]]-=1.f;
        }
    }else for(int l=0;l<k;l++)scores[l]=conditional_score(m,s,v,l,1.f,1.f);
    if(amara){
        int c=min(63,max(0,(int)floorf(64.f*t/(1.f+t)+.5f)));
        int best= maximize ? -2147483647 : 2147483647,selected=0;
        // Literal pair comparator: MAX ties B then first pair; MIN ties A then last pair.
        for(int a=0;a<k;a+=2){
            int va=mixed((int)scores[a]*256,noise_lut[curand(&rng)&255],c),winner=a,value=va;
            if(a+1<k){int vb=mixed((int)scores[a+1]*256,noise_lut[curand(&rng)&255],c);
                if(maximize ? vb>=va : vb<va){winner=a+1;value=vb;}}
            if(maximize ? value>best : value<=best){best=value;selected=winner;}
        }return selected;
    }
    float maximum=-INFINITY,total=0;
    for(int l=0;l<k;l++){scores[l]*=(maximize?1.f:-1.f)/t;maximum=fmaxf(maximum,scores[l]);}
    for(int l=0;l<k;l++){scores[l]=expf(scores[l]-maximum);total+=scores[l];}
    float u=fminf(curand_uniform(&rng),0x1.fffffep-1f)*total,prefix=0;
    for(int l=0;l<k;l++){prefix+=scores[l];if(u<prefix)return l;}return k-1;
}
__global__ void collect(View m,int chains,int burn,int sweeps,float temp,bool amara,bool maximize,bool anneal,unsigned long long seed,int* trace,int* endpoints,RNG* rng){
    extern __shared__ int state[];
    __shared__ int sum[256],best;
    int chain=blockIdx.x,tid=threadIdx.x,obs=anneal?1:4;
    for(int v=tid;v<m.n;v+=blockDim.x){RNG r;curand_init(seed,(unsigned long long)chain*m.n+v,0,&r);state[v]=curand(&r)%m.labels[v];rng[chain*m.n+v]=r;endpoints[(chain*2)*m.n+v]=state[v];}
    __syncthreads();
    for(int step=-1;step<burn+sweeps;step++){
        if(step>=0){float t=anneal?2.f-1.9f*step/max(1,sweeps-1):temp;
            for(int phase=0;phase<m.phases;phase++){
                for(int j=m.phase_offsets[phase]+tid;j<m.phase_offsets[phase+1];j+=blockDim.x){int v=m.order[j];RNG r=rng[chain*m.n+v];int label=choice(m,state,v,r,t,amara,maximize);state[v]=label;rng[chain*m.n+v]=r;}
                __syncthreads();
            }
        }
        if(step<burn && step!=-1)continue;
        int partial=0;
        for(int v=tid;v<m.n;v+=blockDim.x)partial+=(int)conditional_score(m,state,v,state[v],1.f,1.f);
        sum[tid]=partial;__syncthreads();
        for(int d=128;d;d>>=1){if(tid<d)sum[tid]+=sum[tid+d];__syncthreads();}
        if(tid==0){int arity=m.factors[0].arity,obj=sum[0]/arity;
            bool cut=maximize&&m.labels[0]==2;
            if(maximize&&m.labels[0]>2)obj=m.offsets[m.n]/2-obj;
            if(step==-1)best=obj;else best=cut?max(best,obj):min(best,obj);
            if(step>=burn){size_t idx=((size_t)chain*sweeps+step-burn)*obs;trace[idx]=anneal?best:obj;
                if(!anneal){trace[idx+1]=(state[0]==0);trace[idx+2]=(state[m.n/2]==0);trace[idx+3]=(state[m.n-1]==0);}}
        }__syncthreads();
    }
    for(int v=tid;v<m.n;v+=blockDim.x)endpoints[(chain*2+1)*m.n+v]=state[v];
}
int main(int argc,char**argv){try{
    if(argc!=11)throw std::runtime_error("quality model output backend chains burn sweeps temp anneal seed maximize");
    HostModel h(argv[1]);std::string output=argv[2];bool amara=std::string(argv[3])=="AMARA";
    int chains=std::stoi(argv[4]),burn=std::stoi(argv[5]),sweeps=std::stoi(argv[6]);float temp=std::stof(argv[7]);bool anneal=std::stoi(argv[8]);auto seed=std::stoull(argv[9]);bool maximize=std::stoi(argv[10]);
    if(chains<1||sweeps<1||burn<0||temp<=0||(anneal&&burn))throw std::runtime_error("invalid protocol");
    for(auto f:h.factors)if(!((f.type==1&&f.weight==1&&f.arity==2)||(f.type==3&&f.arity==3)))throw std::runtime_error("unit factors only");
    View m={h.n,h.phases,upload(h.labels),upload(h.probability),upload(h.offsets),upload(h.args),upload(h.phase_offsets),upload(h.order),upload(h.factors),upload(h.values)};
    int obs=anneal?1:4;size_t count=(size_t)chains*sweeps*obs;int *trace,*ends;RNG* rng;
    CHECK(cudaMalloc(&trace,count*4));CHECK(cudaMalloc(&ends,(size_t)chains*2*h.n*4));CHECK(cudaMalloc(&rng,(size_t)chains*h.n*sizeof(RNG)));
    auto start=std::chrono::steady_clock::now();
    collect<<<chains,256,h.n*4>>>(m,chains,burn,sweeps,temp,amara,maximize,anneal,seed,trace,ends,rng);CHECK(cudaGetLastError());CHECK(cudaDeviceSynchronize());
    double seconds=std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();
    std::vector<int> data(count),states((size_t)chains*2*h.n);CHECK(cudaMemcpy(data.data(),trace,count*4,cudaMemcpyDeviceToHost));CHECK(cudaMemcpy(states.data(),ends,states.size()*4,cudaMemcpyDeviceToHost));
    std::ofstream out(output,std::ios::binary);int header[]={chains,sweeps,obs,h.n};out.write((char*)header,16);out.write((char*)data.data(),data.size()*4);out.write((char*)states.data(),states.size()*4);if(!out)throw std::runtime_error("output failure");
    std::cout<<"{\"collection_seconds\":"<<seconds<<",\"not_baseline_timing\":true}"<<std::endl;
}catch(std::exception& e){std::cerr<<e.what()<<std::endl;return 1;}}
