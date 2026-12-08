"""Main four panels from figures_20261011_risc_comparison/build.py."""
import numpy as np
from matplotlib.patches import Patch
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name("tools.pyz")))

from figure_csv import read_tables
from rebuttal.style import COLORS, EDGE_PT, export, figure, plot_args, plt

STAGES=[('compute','#7294D4'),('sample','#81C784'),('control','#B39DDB')]
BAR_WIDTH=.28
LABELS={'queen13':'Queen13','alarm':'Alarm','water':'Water','andes':'Andes'}
def axis(ax,names):
 ax.set_xticks(range(len(names)),names,rotation=90,ha='center');ax.set_xlim(-.6,len(names)-.4)
 ax.grid(axis='y',alpha=.25);ax.set_axisbelow(True)
def instructions(ax,rows,names,prefix,native):
 x=np.arange(len(rows));total=np.array([float(r[prefix+'total_per_update']) for r in rows]);width=BAR_WIDTH
 amara=np.array([float(native[n]['amara_total']) for n in names])
 ax.bar(x+width/2,amara-1,width,bottom=1,color=COLORS['amara'],edgecolor='black',linewidth=EDGE_PT)
 lower=np.ones(len(rows));cumulative=np.zeros(len(rows))
 for stage,color in STAGES:
  vals=np.array([float(r[prefix+stage+'_per_update']) for r in rows]);cumulative+=vals/total;upper=total**cumulative
  ax.bar(x-width/2,upper-lower,width,bottom=lower,color=color,edgecolor='black',linewidth=EDGE_PT);lower=upper
 assert np.allclose(cumulative,1)
 ax.set_yscale('log');ax.set_ylim(1,10000);ax.set_yticks([1,100,10000]);ax.set_ylabel('Instructions / update');axis(ax,names)

def main():
 args = plot_args(14)
 aia, cv, matched, comparison, counts = read_tables(
     14, args.data_dir, "instruction-breakdown", "matched-performance",
     "aia-matched", "comparison", "risc-instruction-counts",
 )
 summary = [dict(r, amara_best_archived_cycles_per_sweep=r["amara_cycles"]) for r in matched]
 native_by_case = {r["case"]: r for r in comparison}
 runs = [dict(case=r["case"], variant="dsatur_balanced_s10", cycles_per_sweep=r["aia_cycles"]) for r in summary]
 native = {r["workload"]: r for r in counts}
 if len(cv) != 11 or len(aia) != 6 or [r["case"] for r in aia] != [r["case"] for r in summary]:
  raise ValueError("Figure 14 needs the complete matched AIA and CV32 case sets")
 names=[LABELS.get(r['case'],r['case']) for r in aia]
 for r in cv:r['cv_total_per_update']=r['cv_retired_per_update']
 height=54
 fig=figure(height,90)
 plt.rcParams.update({'font.size':7,'axes.labelsize':7,'axes.titlesize':8,'xtick.labelsize':7,'ytick.labelsize':7,'legend.fontsize':7})
 # Equal physical case spacing and bar widths despite 6 vs 11 cases.
 left=.145;gap=.025;available=.805
 aw=available*(len(aia)+.2)/(len(aia)+len(cv)+.4);bw=available-aw
 right=left+aw+gap;ac=left+aw/2;bc=right+bw/2
 # Each plot is 2/3 of its original 21.6 mm height; no annotation footer.
 a=fig.add_axes([left,33.2/height,aw,14.4/height]);b=fig.add_axes([right,33.2/height,bw,14.4/height]);c=fig.add_axes([left,12/height,aw,14.4/height]);d=fig.add_axes([right,12/height,bw,14.4/height])
 instructions(a,aia,names,'',native);instructions(b,cv,[r['workload'] for r in cv],'cv_',native)
 b.set_ylabel('');b.tick_params(axis='y',labelleft=False)
 a.tick_params(axis='x',labelbottom=False);b.tick_params(axis='x',labelbottom=False)
 fig.text(.08,51/height,'(a) #RISC Instructions',fontsize=8,va='center')
 legend=[Patch(facecolor=col,edgecolor='black',label=s.capitalize()) for s,col in STAGES]+[Patch(facecolor=COLORS['amara'],edgecolor='black',label='AMARA')]
 fig.legend(handles=legend,loc='center right',bbox_to_anchor=(.975,51/height),ncol=4,frameon=False,columnspacing=.65,handlelength=1.15,handletextpad=.35,borderaxespad=0,borderpad=0)
 fig.text(.08,29.8/height,'(b) Throughput',fontsize=8,va='center')
 for ax,label in [(a,'AIA'),(b,'AMARA-cv32e40p'),(c,'AIA'),(d,'AMARA-cv32e40p')]:
  ax.text(.025,.965,label,transform=ax.transAxes,va='top',fontsize=7,bbox=dict(facecolor='white',edgecolor='none',pad=.5,alpha=.9))
 throughput=[];x=np.arange(6);width=BAR_WIDTH
 for offset,variant,label,color,hatch in [(1,'amara','AMARA 4-block',COLORS['amara'],None),(-1,'native_s10','AIA native policy','#B0BEC5','//'),(0,'dsatur_balanced_s10','AIA optimized','#7294D4',None)]:
  vals=[]
  for r in summary:
   cycles=float(r['amara_best_archived_cycles_per_sweep']) if variant=='amara' else float(native_by_case[r['case']]['native_cycles_per_sweep']) if variant=='native_s10' else float(next(q for q in runs if q['case']==r['case'] and q['variant']==variant)['cycles_per_sweep'])
   rate=float(r['variables'])*1000/cycles;vals.append(rate)
   throughput.append(dict(case=r['case'],implementation=variant,cycles_per_sweep=cycles,mupdates_s_at_assumed_1GHz=rate,window='full_program_10_sweeps'))
  c.bar(x+offset*width,vals,width,color=color,hatch=hatch,edgecolor='black',linewidth=EDGE_PT,label=label)
 c.set_yscale('log');c.set_ylim(.8,100000);c.set_yticks([1,100,10000]);c.set_ylabel('Throughput(MSps)');axis(c,names)
 x=np.arange(len(cv));width=BAR_WIDTH
 for offset,key,label,color in [(.5,'amara','AMARA',COLORS['amara']),(-.5,'cv','CV32E40P','#7294D4')]:
  vals=[float(r['variables'])*1000/float(r[key+'_cycles_per_sweep']) for r in cv]
  d.bar(x+offset*width,vals,width,color=color,edgecolor='black',linewidth=EDGE_PT,label=label)
 d.set_yscale('log');d.set_ylim(.8,100000);d.set_yticks([1,100,10000]);d.set_ylabel('');axis(d,[r['workload'] for r in cv]);d.tick_params(axis='y',labelleft=False)
 fig.legend(handles=[Patch(facecolor='#B0BEC5',hatch='//',edgecolor='black',label='Native'),Patch(facecolor='#7294D4',edgecolor='black',label='MCMC-IR targeted'),Patch(facecolor=COLORS['amara'],edgecolor='black',label='AMARA')],loc='center right',bbox_to_anchor=(.975,29.8/height),ncol=3,frameon=False,columnspacing=.7,handlelength=1.2,handletextpad=.4,borderaxespad=0,borderpad=0)
 export(fig, args.output, "risc-comparison", 90, 54)


if __name__ == "__main__":
    main()
