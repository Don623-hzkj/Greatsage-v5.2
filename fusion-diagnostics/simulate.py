"""Simulate MAST-U-like measurements and compare three Bayesian inversions."""
import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent
DENSITY = 4.2  # central density in units of 1e19 m^-3
NOISE = {"pickup": 0.002, "flux": 0.0008, "chord": 0.08}
UNITS = {"pickup": "T", "flux": "Wb/rad", "chord": "1e19 m^-2"}
MODES = ("magnetic", "interferometer", "joint")


def marginal(grid, weights):
    # Treat grid points as equal-width prior cells, including the two edge cells.
    cdf = np.cumsum(weights)
    edges = np.r_[grid - (grid[1]-grid[0])/2, grid[-1] + (grid[1]-grid[0])/2]
    lo, hi = np.interp([0.025, 0.975], np.r_[0., cdf], edges)
    return {"mean": float(weights @ grid), "ci95": [float(lo), float(hi)]}


def invert(ip, density, predictions, observation, sigma, selected):
    chi2 = np.zeros((len(ip), len(density)))
    for j in np.flatnonzero(selected):
        chi2 += ((observation[j] - predictions[j])/sigma[j])**2
    weights = np.exp(-0.5 * (chi2 - chi2.min()))
    weights /= weights.sum()
    mean = np.array([np.sum(weights * model) for model in predictions])
    var = np.array([np.sum(weights * (model-value)**2) for model,value in zip(predictions,mean)])
    pred_sd = np.sqrt(var + sigma**2)
    stats = {"ip_kA": marginal(ip,weights.sum(axis=1)),
             "central_ne_1e19": marginal(density,weights.sum(axis=0))}
    return stats, mean, pred_sd, weights


def simulate(lib, output, seed, bias_sigma):
    output.mkdir(parents=True, exist_ok=True)
    kinds, names = lib["kinds"], lib["names"]
    chord = kinds == "chord"
    sigma = np.array([NOISE[k] for k in kinds])
    held = np.zeros(len(names), dtype=bool)
    for kind in NOISE:
        held[np.flatnonzero(kinds == kind)[-1]] = True
    biased = np.flatnonzero(chord)[1]
    truth = lib["truth_response"] * np.where(chord,DENSITY,1.)
    observed = truth + np.random.default_rng(seed).normal(scale=sigma)
    ip = np.linspace(lib["ip"][0],lib["ip"][-1],302)
    ip = (ip[:-1]+ip[1:])/2
    ne_edges = np.linspace(2.,6.,242)
    density = (ne_edges[1:]+ne_edges[:-1])/2
    models = []
    for k, response in zip(kinds, lib["responses"].T):
        value = np.interp(ip,lib["ip"],response)[:,None]
        models.append(value * density if k == "chord" else value)
    interpolation = np.array([np.interp(lib["truth_ip"],lib["ip"],row) for row in lib["responses"].T])
    interp_error = (interpolation-lib["truth_response"])*np.where(chord,DENSITY,1.)/sigma
    summary = {"seed":seed,"true_ip_kA":float(lib["truth_ip"]), "true_central_ne_1e19":DENSITY,
               "interpolation_max_abs_sigma_at_truth":float(np.max(abs(interp_error))),
               "uniform_prior_bounds":{"ip_kA":lib["ip"][[0,-1]].tolist(), "central_ne_1e19":[2,6]},
               "bias_channel":str(names[biased]),"bias_sigma":bias_sigma,"cases":{}}
    rows, posteriors = [], {}
    for case in ("baseline","biased"):
        data = observed.copy()
        if case == "biased":
            data[biased] += bias_sigma*sigma[biased]
        results = {}
        for mode in MODES:
            selected = ~held
            if mode == "magnetic":
                selected = selected & ~chord
            elif mode == "interferometer":
                selected = selected & chord
            stats, means, sds, weights = invert(ip,density,models,data,sigma,selected)
            zscore = (data-means)/sds
            stats["holdout_z"] = {str(n):float(v) for n,v in zip(names[held],zscore[held])}
            if case == "baseline":
                posteriors[mode] = weights
            results[mode] = stats
            for j, name in enumerate(names):
                rows.append([case,mode,name,kinds[j],UNITS[kinds[j]],bool(selected[j]),bool(held[j]),
                             truth[j],data[j],sigma[j],means[j],sds[j],zscore[j]])
        summary["cases"][case] = results
    (output/"summary.json").write_text(json.dumps(summary,indent=2,allow_nan=False)+"\n")
    with (output/"channels.csv").open("w",newline="") as file:
        writer = csv.writer(file)
        writer.writerow("case mode channel kind unit used_in_fit holdout truth observed noise_sd prediction predictive_sd standardized_residual".split())
        writer.writerows(rows)
    plot(lib, output, ip, density, posteriors, summary)
    payload = {"summary": summary, "names": names.tolist(), "kinds": kinds.tolist(),
               "ip": lib["ip"].tolist(), "responses": lib["responses"].tolist(),
               "units": [UNITS[k] for k in kinds], "observations": observed.tolist(),
               "bias": float(bias_sigma*sigma[biased])}
    template = (ROOT / "viewer.html.in").read_text()
    (output/"index.html").write_text(template.replace("__PAYLOAD__",json.dumps(payload).replace("<",r"\u003c")))
    return summary


def plot(lib, output, ip, ne, weights, summary):
    figure, axes = plt.subplots(2,2,figsize=(11,8),layout="constrained")
    geom, posterior, amp, check = axes.flat
    psi_n = (lib["psi"]-lib["axis"][2])/(lib["psi_boundary"]-lib["axis"][2])
    geom.contour(lib["r"],lib["z"],np.ma.masked_where(~lib["core"],psi_n).T,
                 levels=[0.2,0.4,0.6,0.8,0.95],colors="0.5",linewidths=.9)
    geom.plot(lib["limiter_r"],lib["limiter_z"],color="black",lw=.8,label="Limiter")
    for i, radius in enumerate(lib["chord_r"]):
        geom.plot([radius,radius],[-2.2,2.2],color="#009988",alpha=.6,lw=1,label="Chord" if i==0 else None)
    for key,label,marker in [("pickup_rz","Pickup","^"),("loop_rz","Flux loop","s")]:
        geom.scatter(*lib[key].T,label=label,marker=marker,s=22)
    geom.set(xlabel="R (m)",ylabel="Z (m)",title="A    Synthetic diagnostic geometry",aspect="equal")
    geom.legend(fontsize=8,loc="center left",bbox_to_anchor=(1,0.5))
    colors = ["#225ea8","#de8a18","#00846b"]
    for mode,color in zip(MODES,colors):
        w = weights[mode]
        posterior.plot(ip,w.sum(axis=1)/(ip[1]-ip[0]),color=color,label=mode)
        amp.plot(ne,w.sum(axis=0)/(ne[1]-ne[0]),color=color,label=mode)
    posterior.axvline(lib["truth_ip"],ls=":",color="black",label="Truth")
    amp.axvline(DENSITY,ls=":",color="black")
    posterior.set(xlabel="Plasma current (kA)",ylabel="Probability density",title="B    Plasma current")
    posterior.legend(fontsize=8)
    amp.set(xlabel=r"Central density ($10^{19}$ m$^{-3}$)",ylabel="Probability density",title="C    Electron density")
    held = summary["cases"]["baseline"]["joint"]["holdout_z"]
    for idx,mode in enumerate(MODES):
        values = summary["cases"]["baseline"][mode]["holdout_z"].values()
        check.scatter(np.arange(3)+(idx-1)*.13,list(values),color=colors[idx],label=mode)
    check.axhspan(-2,2,color="0.94",zorder=0)
    check.axhline(0,color="gray",lw=.8)
    check.set_xticks(np.arange(3),list(held),rotation=15)
    check.set(ylabel="Residual / predictive SD",title="D    Held-out measurements")
    figure.savefig(output/"overview.png",dpi=155)
    plt.close(figure)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library",type=Path,default=ROOT/"data/mastu.npz")
    parser.add_argument("--output",type=Path,default=ROOT/"results")
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--bias-sigma",type=float,default=5.)
    args = parser.parse_args()
    if not np.isfinite(args.bias_sigma):
        parser.error("--bias-sigma must be finite")
    with np.load(args.library,allow_pickle=False) as lib:
        result = simulate(lib,args.output,args.seed,args.bias_sigma)
    print(json.dumps(result["cases"]["baseline"]["joint"],indent=2))
