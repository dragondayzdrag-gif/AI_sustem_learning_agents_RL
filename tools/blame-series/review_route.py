"""Сравнить реальные траектории двух моделей на одной расстановке."""

import argparse
import csv
import gzip
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle


def read_replay(folder, label, phase, map_name, seed):
    prefix = folder / f"{label}-{phase}"
    walls = None
    for line in Path(str(prefix) + "-meta.txt").read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("reference_checkpoint_settings="):
            settings = json.loads(line.split("=", 1)[1])
        if line.startswith(f"map={map_name};walls="):
            value = line.split(";walls=", 1)[1]
            walls = [list(map(float, box.split(","))) for box in value.split("|") if box]
    if walls is None:
        raise ValueError(f"Геометрия карты {map_name} отсутствует.")
    with gzip.open(str(prefix) + "-trajectory.csv.gz", "rt", encoding="utf-8-sig", newline="") as handle:
        points = []
        scores = []
        for row in csv.DictReader(handle):
            if row["map"] != map_name or int(row["start_seed"]) != seed:
                if points:
                    break
                continue
            if int(row["step"]) != len(points) + 1:
                raise ValueError("Нарушена последовательность шагов.")
            points.append((float(row["x"]) + settings["TankSize"]/2, float(row["y"]) + settings["TankSize"]/2))
            scores.append(int(row["score"]))
    if len(points) != 20000:
        raise ValueError("Для сравнения нужен полный показ в 20 000 шагов.")
    return settings, walls, points, scores


def draw(folder, labels, titles, output, phase, map_name, seed):
    if len(labels) < 2 or len(labels) != len(titles):
        raise ValueError("Каждой сравниваемой модели нужен свой заголовок.")
    fig, axes = plt.subplots(1, len(labels), figsize=(5.75 * len(labels), 4.9), facecolor="white")
    reference = None
    for ax, label, title in zip(axes, labels, titles):
        settings, walls, points, scores = read_replay(folder, label, phase, map_name, seed)
        geometry = (settings["Width"], settings["Height"], walls)
        if reference is not None and geometry != reference:
            raise ValueError("У сравниваемых моделей разные карты.")
        reference = geometry
        width, height, _ = geometry
        ax.set(xlim=(0,width), ylim=(height,0), aspect="equal", facecolor="#f1f4f3")
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_color("#9aa9ab")
        for x,y,w,h in walls:
            ax.add_patch(Rectangle((x,y),w,h,color="#7b868b"))
        xs, ys = zip(*points)
        ax.plot(xs[:15000],ys[:15000],color="#2b8195",lw=1.6,alpha=0.75)
        ax.plot(xs[15000:],ys[15000:],color="#bc4c25",lw=2.6)
        if len(set(points[15000:])) == 1:
            ax.scatter(xs[-1],ys[-1],s=65,facecolors="none",edgecolors="#bc4c25",linewidth=2)
        collected = [i for i,total in enumerate(scores) if total > (scores[i-1] if i else 0)]
        if collected:
            ax.scatter([xs[i] for i in collected],[ys[i] for i in collected],s=40,marker="D",
                       facecolors="#23703b",edgecolors="white",linewidth=0.7,zorder=4)
        ax.set_title(title, fontsize=14,loc="left",pad=10)
        subtitle = f"Захватов за показ — {scores[-1]}    ·    За последние 5 000 шагов — {scores[-1]-scores[14999]}"
        ax.set_xlabel(subtitle,loc="left",fontsize=10,labelpad=9)
    fig.suptitle(f"Движение центра танка на расстановке {seed}",x=.055,y=.975,ha="left",fontsize=16)
    handles = [Line2D([],[],color="#2b8195",lw=2,label="Шаги 1–15 000"),
               Line2D([],[],color="#bc4c25",lw=2.5,label="Последние 5 000 шагов"),
               Line2D([],[],marker="D",color="#23703b",linestyle="",label="Захват цели")]
    fig.legend(handles=handles,loc="lower center",bbox_to_anchor=(.5,.015),ncol=3,frameon=False,fontsize=10)
    fig.subplots_adjust(left=.055,right=.985,top=.84,bottom=.18,wspace=.08)
    output.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(output,dpi=145,facecolor="white",bbox_inches="tight",pad_inches=.12)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--titles", nargs="+", required=True)
    parser.add_argument("--phase",default="selection")
    parser.add_argument("--map",default="saved-four")
    parser.add_argument("--seed",type=int,default=23017)
    args = parser.parse_args()
    draw(args.results,args.models,args.titles,args.output,args.phase,args.map,args.seed)
