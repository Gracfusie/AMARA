"""Rebuttal sampling_quality_expanded.py four-panel main figure."""
import numpy as np
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name("tools.pyz")))

from figure_csv import read_tables
from rebuttal.style import EDGE_PT, export, figure, plot_args, plt


def main():
    args = plot_args(13)
    ess, rows = read_tables(13, args.data_dir, "ess", "success")
    cases = ["G22", "G49", "Queen13", "uf100", "uf250"]
    x = np.arange(len(cases))
    targets = {"G22": 13345, "G49": 6000, "Queen13": 15, "uf100": 0, "uf250": 0}
    colors={'AMARA':'#FFAB91','GPU':'#7294D4'}
    # Compact two-by-two layout: no row headings, footer, or unused vertical gaps.
    top_height_mm=48*.38*2/3
    bottom_height_mm=48*.385*2/3
    bottom_mm=48*.105
    gap_mm=48*(.52-.105-.385)
    top_bottom_mm=bottom_mm+bottom_height_mm+gap_mm
    height_mm=top_bottom_mm+top_height_mm+48*.1
    fig=figure(height_mm,90)
    plt.rcParams.update({'font.size':7,'axes.labelsize':7,'axes.titlesize':8,
                         'xtick.labelsize':7,'ytick.labelsize':7,'legend.fontsize':7})
    axs=np.array([[fig.add_axes([.15,top_bottom_mm/height_mm,.39,top_height_mm/height_mm]),fig.add_axes([.575,top_bottom_mm/height_mm,.39,top_height_mm/height_mm])],
                  [fig.add_axes([.15,bottom_mm/height_mm,.39,bottom_height_mm/height_mm]),fig.add_axes([.575,bottom_mm/height_mm,.39,bottom_height_mm/height_mm])]])
    for b,dx in [('AMARA',-.18),('GPU',.18)]:
        er=[next(r for r in ess if r['case']==c and r['backend']==b and r['observable']=='objective') for c in cases]
        for col,protocol in enumerate(['same_sweeps','matched_time_gpu10000']):
            sr=[next(r for r in rows if r['case']==c and r['backend']==b and r['protocol']==protocol and int(r['gpu_reference_sweeps'])==10000 and int(r['target'])==targets[c]) for c in cases]
            # Same-time ESS uses the same complete-sweep budget as success.
            # It extrapolates stationary tau; it is not a new timed chain run.
            scales=[int(r['sweeps'])/10000 for r in sr]
            values=[float(r['ess_per_10000_sweeps'])*scale if r['ess_per_10000_sweeps'] else np.nan for r,scale in zip(er,scales)]
            ax=axs[0,col]
            ax.bar(x+dx,values,.34,color=colors[b],edgecolor='black',linewidth=EDGE_PT,label='AMARA' if b=='AMARA' else 'GPU')
            for i,(r,scale) in enumerate(zip(er,scales)):
                if r['ess_bootstrap_low'] and np.isfinite(values[i]):
                    lo,hi=float(r['ess_bootstrap_low'])*scale,float(r['ess_bootstrap_high'])*scale
                    ax.errorbar(i+dx,values[i],yerr=[[max(0,values[i]-lo)],[max(0,hi-values[i])]],fmt='none',color='black',elinewidth=EDGE_PT,capsize=1)
                if not np.isfinite(values[i]):ax.text(i+dx,.05,'NA',ha='center',transform=ax.get_xaxis_transform())
            ax=axs[1,col]
            y=np.array([float(r['success_rate'])*100 for r in sr]);lo=np.array([float(r['wilson_low'])*100 for r in sr]);hi=np.array([float(r['wilson_high'])*100 for r in sr])
            ax.bar(x+dx,y,.34,color=colors[b],edgecolor='black',linewidth=EDGE_PT)
            ax.errorbar(x+dx,y,yerr=[np.maximum(0,y-lo),np.maximum(0,hi-y)],fmt='none',color='black',elinewidth=EDGE_PT,capsize=1)
    for col in range(2):
        axs[0,col].set_yscale('log');axs[0,col].set_ylim(100,2e6)
        axs[0,col].set_yticks([1e2,1e3,1e4,1e5,1e6])
        axs[1,col].set_ylim(0,125);axs[1,col].set_yticks([0,50,100])
        for row in range(2):
            ax=axs[row,col];ax.set_xticks(x,['G22','G49','Queen13','uf100','uf250'],rotation=0,fontsize=5.5)
            ax.set_xlim(-.6,4.6);ax.grid(axis='y',alpha=.25);ax.set_axisbelow(True)
            ax.tick_params(axis='x',pad=1.5,length=2)
            ax.tick_params(axis='y',pad=2)
            if row==0:ax.tick_params(axis='x',labelbottom=False)
            if col==1:ax.tick_params(axis='y',labelleft=False)
    axs[0,0].set_ylabel('ESS/s');axs[1,0].set_ylabel('Quality\n(Success Rate/%)',fontsize=6,labelpad=3)
    for col,title in enumerate(['Same sweeps','Same time']):
        axs[0,col].set_title(title,loc='center',pad=2,fontsize=7)
    axs[0,0].legend(loc='upper left',borderaxespad=.2,ncol=2,frameon=False,columnspacing=.9,handlelength=1.2,handletextpad=.4)
    export(fig, args.output, "sampling-quality", 90, 35.76, inline_descendants=True)


if __name__ == "__main__":
    main()
