// Greatsage 6.0 · Unified Bayesian Inversion Engine ("Invert Everything")
// Works offline in JavaScriptCore across all 21 Open-21 synthetic models and T1 virtual 10.
//
// Four coupled MINERVA-style inverse solvers:
//   1. invertAllDiagnostics : Shared 7-parameter kinetic & impurity state posterior
//                             [ne0, alpha_n, te0, ti0, alpha_T, v0, zeff]
//                             from ALL 6 diagnostics (TS, ECE, CXRS, Bolo, Neutron, SXR)
//                             with optional nuisance calibration (gain_ts, eff_neutron),
//                             MAP via bounded Levenberg-Marquardt, Laplace covariance,
//                             radial profile 95% credible bands, 7x7 correlation matrix,
//                             KL information gain (bits), and per-diagnostic chi2/dof.
//   2. invertMagneticsGP    : Exact derivative-covariance Gaussian process for
//                             flux loops (psi) and oriented magnetic probes (B.n)
//                             with log marginal likelihood hyperparameter tuning,
//                             2D psi & |Bp| posterior mean/SD maps, O-point recovery,
//                             leave-out/cross-layout scoring, and anomaly detection.
//   3. invertCurrentTomo    : Exact axisymmetric toroidal filament Green's function
//                             (elliptic integrals K, E via AGM) Bayesian GP tomography
//                             reconstructing Jphi(R,Z), sigma_J, Ip +/- 1sigma, centroid,
//                             and channel z-scores directly from any device equilibrium.
//   4. invertOptimalDesign  : Greedy Bayesian D-optimal (maximum mutual information /
//                             log-det reduction) sensor placement along the first wall.

(function () {
  const MU0 = 4e-7 * Math.PI;
  const FOUR_PI = 4 * Math.PI;

  // -------------------- Linear Algebra Helpers --------------------
  function cholesky(A, n) {
    const L = new Float64Array(n * n);
    for (let i = 0; i < n; i++) {
      for (let j = 0; j <= i; j++) {
        let s = A[i * n + j];
        for (let k = 0; k < j; k++) s -= L[i * n + k] * L[j * n + k];
        if (i === j) {
          if (!(s > 0) || !Number.isFinite(s)) return null;
          L[i * n + i] = Math.sqrt(s);
        } else {
          L[i * n + j] = s / L[j * n + j];
        }
      }
    }
    return L;
  }

  function cholSolve(L, b, n) {
    const y = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      let s = b[i];
      for (let k = 0; k < i; k++) s -= L[i * n + k] * y[k];
      y[i] = s / L[i * n + i];
    }
    const x = new Float64Array(n);
    for (let i = n - 1; i >= 0; i--) {
      let s = y[i];
      for (let k = i + 1; k < n; k++) s -= L[k * n + i] * x[k];
      x[i] = s / L[i * n + i];
    }
    return x;
  }

  function cholLogDet(L, n) {
    let s = 0;
    for (let i = 0; i < n; i++) s += Math.log(L[i * n + i]);
    return 2 * s;
  }

  function cholInverse(L, n) {
    const inv = new Float64Array(n * n);
    const e = new Float64Array(n);
    for (let col = 0; col < n; col++) {
      e.fill(0);
      e[col] = 1;
      const x = cholSolve(L, e, n);
      for (let row = 0; row < n; row++) inv[row * n + col] = x[row];
    }
    return inv;
  }

  function mulberry32(seed) {
    let state = (seed >>> 0) || 1;
    const u = () => {
      state = (Math.imul(1664525, state) + 1013904223) >>> 0;
      return (state + 0.5) / 4294967296;
    };
    return () => Math.sqrt(-2 * Math.log(u())) * Math.cos(2 * Math.PI * u());
  }

  function getStaticRecord(catalogName, device) {
    const isOpen = catalogName === 'open21';
    const cat = isOpen ? bundle.staticOpen21 : bundle.staticT1;
    if (!cat || !Object.hasOwn(cat, device)) throw Error('Missing equilibrium for ' + device);
    return cat[device];
  }

  // -------------------- Complete Elliptic Integrals K(m), E(m) via AGM --------------------
  // Parameter m = k^2 in [0, 1). Exact to ~1e-14 across the full domain.
  function ellipKE(m) {
    if (m <= 0) return [Math.PI / 2, Math.PI / 2];
    if (m >= 1 - 1e-13) m = 1 - 1e-13;
    let a = 1.0;
    let b = Math.sqrt(1.0 - m);
    let cSum = 0.0;
    let pow2 = 0.5;
    for (let iter = 0; iter < 24; iter++) {
      const c = 0.5 * (a - b);
      pow2 *= 2.0;
      cSum += pow2 * c * c;
      const an = 0.5 * (a + b);
      const bn = Math.sqrt(a * b);
      a = an;
      b = bn;
      if (c < 1e-14 * a) break;
    }
    const K = Math.PI / (2.0 * a);
    const E = K * (1.0 - 0.5 * cSum);
    return [K, E];
  }

  // Axisymmetric toroidal filament Green's function psi = G * I [Wb/rad]
  // Satisfies Delta* psi = -mu0 * R * I * delta(R-Rc, Z-Zc).
  function greenPsi(R, Z, Rc, Zc) {
    if (R <= 1e-9 || Rc <= 1e-9) return 0;
    const d2 = (R + Rc) * (R + Rc) + (Z - Zc) * (Z - Zc);
    const k2 = Math.min(1 - 1e-12, Math.max(1e-15, (4 * R * Rc) / Math.max(d2, 1e-30)));
    const k = Math.sqrt(k2);
    const [K, E] = ellipKE(k2);
    return (MU0 / Math.PI) * Math.sqrt(R * Rc) / k * ((1 - 0.5 * k2) * K - E);
  }

  // Exact analytical B_R = -(1/R) dpsi/dZ, B_Z = (1/R) dpsi/dR for a circular filament I=1 at (Rc, Zc).
  function greenBRZ(R, Z, Rc, Zc) {
    if (R <= 1e-9 || Rc <= 1e-9) return [0, 0];
    const dz = Z - Zc;
    const sumR = R + Rc, diffR = R - Rc;
    const A = sumR * sumR + dz * dz;
    const B = diffR * diffR + dz * dz;
    if (B < 1e-18) return [0, 0];
    const k2 = Math.min(1 - 1e-12, Math.max(1e-15, (4 * R * Rc) / A));
    const [K, E] = ellipKE(k2);
    const sqrtA = Math.sqrt(A);
    const pref = MU0 / (2 * Math.PI * sqrtA);
    const br = pref * (dz / R) * (-K + ((Rc * Rc + R * R + dz * dz) / B) * E);
    const bz = pref * (K + ((Rc * Rc - R * R - dz * dz) / B) * E);
    return [br, bz];
  }

  function greenSensor(r, z, angle, Rc, Zc) {
    if (angle === null || angle === undefined) return greenPsi(r, z, Rc, Zc);
    const [br, bz] = greenBRZ(r, z, Rc, Zc);
    return br * Math.cos(angle) + bz * Math.sin(angle);
  }

  // =========================================================================
  // 1. MULTI-DIAGNOSTIC JOINT BAYESIAN INVERSION (MINERVA 7-Parameter State)
  // =========================================================================
  const PARAM_META = [
    { key: 'ne0',     label: 'nₑ₀',    unit: '10¹⁹ m⁻³', min: 0.2,  max: 40.0 },
    { key: 'alphaN',  label: 'αₙ',     unit: '',         min: 0.3,  max: 3.0  },
    { key: 'te0',     label: 'Tₑ₀',    unit: 'keV',      min: 0.08, max: 25.0 },
    { key: 'ti0',     label: 'Tᵢ₀',    unit: 'keV',      min: 0.08, max: 25.0 },
    { key: 'alphaT',  label: 'αₜ',     unit: '',         min: 0.3,  max: 2.5  },
    { key: 'v0',      label: 'v₀',     unit: 'km/s',     min: -240, max: 240  },
    { key: 'zeff',    label: 'Zₑff',   unit: '',         min: 1.0,  max: 6.0  },
  ];

  // Fast precomputed forward-model cache per device equilibrium
  const diagCache = new Map();

  function buildDeviceForwardCache(catalogName, device) {
    const cacheKey = catalogName + '::' + device;
    if (diagCache.has(cacheKey)) return diagCache.get(cacheKey);
    const g = getStaticRecord(catalogName, device);
    const { r, z, shape, points, sampleZ, fvac } = g;
    const nr = r.length, nz = z.length, size = nr * nz;
    const dr = r[1] - r[0], dz = z[1] - z[0], area = dr * dz;
    const kMid = z.reduce((best, v, j) => (Math.abs(v - sampleZ) < Math.abs(z[best] - sampleZ) ? j : best), 0);
    const midOff = kMid * nr;

    // 1. Precompute active core plasma indices & midplane interpolation weights for 6 local points
    const active = [];
    for (let p = 0; p < size; p++) if (shape[p] > 0) active.push(p);

    const localPoints = points.map((R) => {
      const i = r.findIndex((x) => x >= R);
      const a = (R - r[i - 1]) / (r[i] - r[i - 1]);
      const uVal = (1 - a) * shape[midOff + i - 1] + a * shape[midOff + i];
      return { R, u: Math.max(1e-6, uVal) };
    });

    // 2. Precompute ECE equatorial ray cells (low-field to high-field)
    const eceCells = [];
    for (let i = nr - 1; i >= 0; i--) {
      const p = midOff + i;
      if (shape[p] > 0) {
        eceCells.push({ i, r: r[i], left: r[i] - dr / 2, right: r[i] + dr / 2, u: shape[p] });
      }
    }

    // 3. Precompute Bolometry / SXR 4-view Radon ray projection matrix (subsampled to ~32 crisp rays for instant inversion)
    const midR = r[Math.floor(nr / 2)], midZ = z[Math.floor(nz / 2)];
    const h = Math.SQRT1_2;
    const cube = (v) => (v > 0 ? v * v * v : 0);
    const rayMap = [];
    for (const [angle, c, s] of [[0, 1, 0], [45, h, h], [90, 0, 1], [135, -h, h]]) {
      const a = Math.abs(c) * dr, b = s * dz, step = Math.max(a, b);
      const origin = c * midR + s * midZ;
      const bins = new Map();
      for (const p of active) {
        const d = c * r[p % nr] + s * z[Math.floor(p / nr)] - origin;
        const k0 = Math.ceil((d - a - b) / step), k1 = Math.floor((d + a + b) / step);
        for (let k = k0; k <= k1; k++) {
          const u = Math.abs(k * step - d);
          if (u >= a + b) continue;
          let weight;
          if (!a || !b) weight = (area / step) * (1 - u / step);
          else {
            const v = a + b - u;
            weight = (area * (cube(v) - 2 * cube(v - a) - 2 * cube(v - b) + cube(v - 2 * a) + cube(v - 2 * b))) / (6 * a * a * b * b);
          }
          if (weight > 1e-14) {
            if (!bins.has(k)) bins.set(k, { angle, q: origin + k * step, p: [], w: [] });
            const row = bins.get(k);
            row.p.push(p);
            row.w.push(weight);
          }
        }
      }
      const sorted = Array.from(bins.values()).sort((x, y) => x.q - y.q);
      // Keep every stride-th ray so each view has ~16 representative chords (~64 total rays)
      const stride = Math.max(1, Math.floor(sorted.length / 16));
      for (let m = 0; m < sorted.length; m += stride) rayMap.push(sorted[m]);
    }
    // Map global cell indices p -> compact active index 0..active.length-1
    const activeIndex = new Int32Array(size).fill(-1);
    for (let k = 0; k < active.length; k++) activeIndex[active[k]] = k;
    const raysCompact = rayMap.map((row) => ({
      angle: row.angle,
      q: row.q,
      idx: Int32Array.from(row.p.map((p) => activeIndex[p])),
      w: Float64Array.from(row.w),
    }));

    // 4. Precompute core plasma volumes & shape values for active cells
    const uActive = Float64Array.from(active.map((p) => shape[p]));
    const volActive = Float64Array.from(active.map((p) => 2 * Math.PI * r[p % nr] * area));
    const logUActive = Float64Array.from(uActive, (u) => Math.log(Math.max(u, 1e-12)));

    // 5. Precompute TS (1064 nm, 90°) & CXRS (C VI 529.06 nm, 25°) spectral constants
    const tsLaser = 1064, restE = 510.99895;
    const tsGain = 0.8 * (tsLaser * 1e-9) / (6.62607015e-34 * 299792458) * 1e19 * 0.012 * (2.8179403262e-15) ** 2 * 0.02 * 0.07;
    const tsStep = 25; // compact 41 bins for ultra-fast multi-point joint fit
    const tsLam = Array.from({ length: 41 }, (_, i) => tsLaser + (i - 20) * tsStep);
    const tsGeom = 2 * (1 - Math.cos(Math.PI / 2));
    const tsFac = tsLam.map((lam) => {
      const u = lam / tsLaser;
      const trans = 1 - 0.995 * Math.exp(-0.5 * ((lam - tsLaser) / 6) ** 2);
      return trans * tsGain * tsStep / tsLaser / (u * u * Math.sqrt(tsGeom * u + (u - 1) ** 2));
    });
    const tsEn = tsLam.map((lam) => {
      const u = lam / tsLaser;
      const q = (u - 1) ** 2 / (tsGeom * u);
      return restE * q / (Math.sqrt(1 + q) + 1);
    });

    const cxLine = 529.06, cKmS = 299792.458, cRest = 12 * 931494.10242;
    const cxInstVar = (0.1 / Math.sqrt(8 * Math.LN2)) ** 2;
    const cxGain = 5200, cxStep = 0.05;
    const cxLam = Array.from({ length: 49 }, (_, i) => cxLine + (i - 24) * cxStep);
    const cxProj = Math.cos(25 * Math.PI / 180);

    const entry = {
      g, active, uActive, logUActive, volActive, localPoints, eceCells, raysCompact, fvac,
      ts: { lam: tsLam, fac: tsFac, en: tsEn, restE, extraVar: 2 * (8 + 4) },
      cx: { lam: cxLam, line: cxLine, cKmS, cRest, instVar: cxInstVar, gain: cxGain, step: cxStep, proj: cxProj, extraVar: 2 * (8 + 4) },
    };
    diagCache.set(cacheKey, entry);
    return entry;
  }

  // Evaluate Bosch-Hale D(d,n)3He thermal reactivity [m^3/s]
  function ddReactivity(T) {
    if (T < 0.2) return 0;
    const Tc = Math.min(T, 99);
    const theta = Tc / (1 - 0.00585778 * Tc / (1 + Tc * (0.00768222 - 0.000002964 * Tc)));
    const xi = Math.cbrt((31.397 * 31.397) / (4 * theta));
    return 5.4336e-18 * theta * Math.sqrt(xi / (937814 * Tc * Tc * Tc)) * Math.exp(-3 * xi);
  }

  // Fast unified forward model mapping shared state theta[0..6] + nuisances [gainTS, effN] -> flat observation vector per diagnostic
  function evalAllForward(cache, theta, nuisance, enabled) {
    const [ne0, alphaN, te0, ti0, alphaT, v0, zeff] = theta;
    const [gainTS, effNeutron] = nuisance;
    const { uActive, logUActive, volActive, localPoints, eceCells, raysCompact, fvac, ts, cx } = cache;
    const nAct = uActive.length;

    const out = {};

    // Compute active cell profiles only if a 2D integral diagnostic is enabled
    let neA, teA, tiA;
    if (enabled.bolo || enabled.sxr || enabled.neutron) {
      neA = new Float64Array(nAct);
      teA = new Float64Array(nAct);
      tiA = new Float64Array(nAct);
      for (let k = 0; k < nAct; k++) {
        const lu = logUActive[k];
        neA[k] = ne0 * Math.exp(alphaN * lu);
        teA[k] = te0 * Math.exp(alphaT * lu);
        tiA[k] = ti0 * Math.exp(alphaT * lu);
      }
    }

    // 1. TS (6 radial points x 41 wavelength bins) -> sensitive to ne0, alphaN, te0, alphaT, gainTS
    if (enabled.ts) {
      const y = new Float64Array(localPoints.length * ts.lam.length);
      let off = 0;
      for (const lp of localPoints) {
        const ne = gainTS * ne0 * Math.pow(lp.u, alphaN);
        const te = Math.max(0.02, te0 * Math.pow(lp.u, alphaT));
        const a = ts.restE / (2 * te);
        const coeff = ne * Math.sqrt(a / Math.PI) * (1 - 15 / (16 * a) + 345 / (512 * a * a));
        for (let i = 0; i < ts.lam.length; i++) y[off++] = coeff * ts.fac[i] * Math.exp(-ts.en[i] / te);
      }
      out.ts = y;
    }

    // 2. ECE (X2 radiometer along midplane) -> sensitive to te0, alphaT (and weak cutoff sensitivity to ne0, alphaN)
    if (enabled.ece) {
      const e = 1.602176634e-19, me = 9.1093837139e-31, eps0 = 8.8541878188e-12;
      const gyro = (e / (2 * Math.PI * me)) * 1e-9;
      const plasmaC = (Math.sqrt(1e19 * e * e / (me * eps0)) / (2 * Math.PI)) * 1e-9;
      let outerCut = 0;
      const y = new Float64Array(eceCells.length);
      const tau = 3.0;
      for (let m = 0; m < eceCells.length; m++) {
        const c = eceCells[m];
        const ne = ne0 * Math.pow(c.u, alphaN);
        const te = te0 * Math.pow(c.u, alphaT);
        const fp = plasmaC * Math.sqrt(ne);
        const fc = gyro * fvac / c.left;
        const cutoff = Math.max(outerCut, Math.SQRT2 * fp);
        const lo = 2 * gyro * fvac / c.right, hi = 2 * gyro * fvac / c.left;
        const pass = Math.max(0, hi - Math.max(lo, cutoff)) / (hi - lo);
        const depth = tau * (ne / Math.max(ne0, 1e-9));
        y[m] = (-Math.expm1(-depth)) * pass * te;
        if (fp > 0) outerCut = Math.max(outerCut, fc / 2 + Math.hypot(fc / 2, fp));
      }
      out.ece = y;
    }

    // 3. CXRS (6 radial points x 49 wavelength bins) -> sensitive to ti0, alphaT, v0, ne0, alphaN
    if (enabled.cxrs) {
      const y = new Float64Array(localPoints.length * cx.lam.length);
      let off = 0;
      for (const lp of localPoints) {
        const ne = ne0 * Math.pow(lp.u, alphaN);
        const ti = Math.max(0.02, ti0 * Math.pow(lp.u, alphaT));
        const vel = v0 * Math.sqrt(lp.u);
        const mean = cx.line * (1 + vel * cx.proj / cx.cKmS);
        const variance = (cx.line * cx.line * ti) / cx.cRest + cx.instVar;
        const scale = (ne * cx.gain * cx.step) / Math.sqrt(2 * Math.PI * variance);
        for (let i = 0; i < cx.lam.length; i++) {
          const d = cx.lam[i] - mean;
          y[off++] = scale * Math.exp((-0.5 * d * d) / variance);
        }
      }
      out.cxrs = y;
    }

    // 4. Bolometry (broadband bremsstrahlung) -> sensitive to ne0^2 * zeff * sqrt(te0)
    if (enabled.bolo) {
      const em = new Float64Array(nAct);
      for (let k = 0; k < nAct; k++) em[k] = 1.54 * 1.1 * neA[k] * neA[k] * zeff * Math.sqrt(1000 * teA[k]);
      const y = new Float64Array(raysCompact.length);
      for (let m = 0; m < raysCompact.length; m++) {
        const { idx, w } = raysCompact[m];
        let s = 0;
        for (let j = 0; j < idx.length; j++) s += em[idx[j]] * w[j];
        y[m] = s / FOUR_PI;
      }
      out.bolo = y;
    }

    // 5. Soft X-ray (1-10 keV band bremsstrahlung) -> breaks ne0-zeff-te0 degeneracy sharply!
    if (enabled.sxr) {
      const lowKeV = 1.0;
      const em = new Float64Array(nAct);
      for (let k = 0; k < nAct; k++) {
        const T = Math.max(teA[k], 1e-4);
        const frac = Math.exp(-lowKeV / T) * (-Math.expm1(-(10 - lowKeV) / T));
        em[k] = 1.54 * 1.1 * neA[k] * neA[k] * zeff * Math.sqrt(1000 * T) * frac;
      }
      const y = new Float64Array(raysCompact.length);
      for (let m = 0; m < raysCompact.length; m++) {
        const { idx, w } = raysCompact[m];
        let s = 0;
        for (let j = 0; j < idx.length; j++) s += em[idx[j]] * w[j];
        y[m] = s / FOUR_PI;
      }
      out.sxr = y;
    }

    // 6. D-D Neutron (total rate + emission-weighted Ti moment) -> strong constraint on ti0 & ne0^2 * nD^2
    if (enabled.neutron) {
      const dFrac = 0.85;
      let rateSum = 0, tiSum = 0;
      for (let k = 0; k < nAct; k++) {
        const nD = 1e19 * neA[k] * dFrac;
        const rate = 0.5 * nD * nD * ddReactivity(tiA[k]) * volActive[k];
        rateSum += rate;
        tiSum += rate * tiA[k];
      }
      const wTi = rateSum > 0 ? tiSum / rateSum : 0;
      // Use log10(rate + floor) or scaled count + weighted Ti so dynamic range across VEST->ITER stays well-conditioned
      const eff = 2e-7 * effNeutron * 0.1; // 100 ms exposure
      out.neutron = Float64Array.from([Math.log(Math.max(1.0, rateSum * eff)), wTi]);
    }

    return out;
  }

  function invertAllDiagnostics({
    catalog: catalogName = 'open21',
    device = 'ITER',
    truth = null,
    enabled = { ts: true, ece: true, cxrs: true, bolo: true, neutron: true, sxr: true },
    calibrate = false,
    noiseScale = 1.0,
    seed = 42,
    gainTS = 1.06,
    effNeutron = 0.94,
  }) {
    const cache = buildDeviceForwardCache(catalogName, device);
    const nom = cache.g.nominal || { n0: 4.2, te0: 1.8, ti0: 1.5, v0: 65.0 };
    const tState = truth || {
      ne0: nom.n0,
      alphaN: 1.25,
      te0: nom.te0,
      ti0: nom.ti0,
      alphaT: 0.90,
      v0: nom.v0,
      zeff: 1.65,
    };
    const thetaTrue = [tState.ne0, tState.alphaN, tState.te0, tState.ti0, tState.alphaT, tState.v0, tState.zeff];
    const nuisTrue = [calibrate ? gainTS : 1.0, calibrate ? effNeutron : 1.0];

    // Evaluate noiseless truth for ALL 6 diagnostics (for clean residuals & comparison)
    const allEnabled = { ts: true, ece: true, cxrs: true, bolo: true, neutron: true, sxr: true };
    const cleanAll = evalAllForward(cache, thetaTrue, nuisTrue, allEnabled);
    const rand = mulberry32(seed);

    // Build realistic per-channel noise sigma & synthetic observations
    const obsAll = {}, sigAll = {};
    const activeIds = ['ts', 'ece', 'cxrs', 'bolo', 'sxr', 'neutron'].filter((k) => enabled[k]);
    if (activeIds.length === 0) throw Error('Enable at least one diagnostic.');

    // TS
    sigAll.ts = Float64Array.from(cleanAll.ts, (y) => Math.max(1e-3, noiseScale * Math.sqrt(y + cache.ts.extraVar)));
    obsAll.ts = Float64Array.from(cleanAll.ts, (y, i) => y + sigAll.ts[i] * rand());
    // ECE
    sigAll.ece = Float64Array.from(cleanAll.ece, (y) => Math.max(1e-4, noiseScale * Math.hypot(0.0004 * Math.max(tState.te0, 1), 0.018 * y)));
    obsAll.ece = Float64Array.from(cleanAll.ece, (y, i) => y + sigAll.ece[i] * rand());
    // CXRS
    sigAll.cxrs = Float64Array.from(cleanAll.cxrs, (y) => Math.max(1e-3, noiseScale * Math.sqrt(y + cache.cx.extraVar)));
    obsAll.cxrs = Float64Array.from(cleanAll.cxrs, (y, i) => y + sigAll.cxrs[i] * rand());
    // Bolometry
    const maxBolo = Math.max(1e-12, ...cleanAll.bolo);
    sigAll.bolo = Float64Array.from(cleanAll.bolo, (y) => Math.max(1e-12, noiseScale * Math.max(0.012 * maxBolo, 0.015 * y)));
    obsAll.bolo = Float64Array.from(cleanAll.bolo, (y, i) => y + sigAll.bolo[i] * rand());
    // SXR
    const maxSxr = Math.max(1e-12, ...cleanAll.sxr);
    sigAll.sxr = Float64Array.from(cleanAll.sxr, (y) => Math.max(1e-12, noiseScale * Math.max(0.012 * maxSxr, 0.015 * y)));
    obsAll.sxr = Float64Array.from(cleanAll.sxr, (y, i) => y + sigAll.sxr[i] * rand());
    // Neutron
    const nCounts = Math.exp(cleanAll.neutron[0]);
    const sigLogRate = Math.max(0.02, noiseScale * Math.max(0.03, 1 / Math.sqrt(Math.max(nCounts, 1))));
    const sigWTi = Math.max(0.02, noiseScale * Math.max(0.03, 0.04 * Math.max(tState.ti0, 0.5)));
    sigAll.neutron = Float64Array.from([sigLogRate, sigWTi]);
    obsAll.neutron = Float64Array.from([
      cleanAll.neutron[0] + sigLogRate * rand(),
      Math.max(0.05, cleanAll.neutron[1] + sigWTi * rand()),
    ]);

    // Weakly informative Gaussian prior centered at nominal device operating point (broad enough not to bias MAP)
    const nParams = calibrate ? 9 : 7;
    const priorMean = [
      Math.max(0.5, nom.n0 * 0.95), 1.2, Math.max(0.2, nom.te0 * 0.92), Math.max(0.2, nom.ti0 * 0.92),
      0.95, nom.v0 * 0.85, 2.0,
    ];
    const priorSd = [
      Math.max(1.5, nom.n0 * 0.8), 0.75, Math.max(1.0, nom.te0 * 0.85), Math.max(1.0, nom.ti0 * 0.85),
      0.60, 120.0, 1.5,
    ];
    const lo = PARAM_META.map((m) => m.min);
    const hi = PARAM_META.map((m) => m.max);
    if (calibrate) {
      priorMean.push(1.0, 1.0);
      priorSd.push(0.15, 0.18);
      lo.push(0.6, 0.5);
      hi.push(1.4, 1.5);
    }

    // Helper: pack residuals for active diagnostics
    function packResiduals(pred) {
      const chunks = [];
      let total = 0;
      for (const id of activeIds) total += pred[id].length;
      const r = new Float64Array(total);
      let off = 0;
      for (const id of activeIds) {
        const p = pred[id], o = obsAll[id], s = sigAll[id];
        for (let i = 0; i < p.length; i++) r[off++] = (p[i] - o[i]) / s[i];
      }
      return r;
    }

    const scaleStep = priorSd.map((s) => Math.max(1e-3, s * 1e-3));
    function unpack(x) {
      return [x.slice(0, 7), calibrate ? [x[7], x[8]] : [1.0, 1.0]];
    }
    function clamp(x) {
      const y = new Array(nParams);
      for (let i = 0; i < nParams; i++) y[i] = Math.min(hi[i], Math.max(lo[i], x[i]));
      return y;
    }
    function costOf(x, resVec) {
      let c = 0;
      for (let i = 0; i < resVec.length; i++) c += resVec[i] * resVec[i];
      for (let j = 0; j < nParams; j++) {
        const d = (x[j] - priorMean[j]) / priorSd[j];
        c += d * d;
      }
      return c;
    }

    // Start from perturbed initial guess (so solver proves genuine convergence from away from truth!)
    let x = priorMean.slice();
    x[0] = Math.min(hi[0], Math.max(lo[0], tState.ne0 * 0.78));
    x[1] = 1.05;
    x[2] = Math.min(hi[2], Math.max(lo[2], tState.te0 * 0.80));
    x[3] = Math.min(hi[3], Math.max(lo[3], tState.ti0 * 0.82));
    x[4] = 1.1;
    x[5] = tState.v0 * 0.6;
    x[6] = 2.4;
    x = clamp(x);

    // Precompute prior precision diagonal
    const priorPrec = priorSd.map((s) => 1 / (s * s));

    function packMask(pred, ids) {
      let total = 0;
      for (const id of ids) total += pred[id].length;
      const r = new Float64Array(total);
      let off = 0;
      for (const id of ids) {
        const p = pred[id], o = obsAll[id], s = sigAll[id];
        for (let i = 0; i < p.length; i++) r[off++] = (p[i] - o[i]) / s[i];
      }
      return r;
    }

    // Bounded Levenberg-Marquardt MAP optimization over a chosen diagnostic subset
    function runLM(xStart, mask, maxIters) {
      const ids = ['ts', 'ece', 'cxrs', 'bolo', 'sxr', 'neutron'].filter((k) => mask[k]);
      let xCur = clamp(xStart.slice());
      let [th, nu] = unpack(xCur);
      let predCur = evalAllForward(cache, th, nu, mask);
      let resCur = packMask(predCur, ids);
      let costCur = costOf(xCur, resCur);
      let lambda = 1e-3;
      const mSub = resCur.length;
      let usedIters = 0;

      for (let it = 0; it < maxIters; it++) {
        usedIters = it + 1;
        const J = new Array(nParams);
        for (let j = 0; j < nParams; j++) {
          const h = Math.min(scaleStep[j], 0.05 * (hi[j] - lo[j]));
          const xp = xCur.slice(), xm = xCur.slice();
          xp[j] = Math.min(hi[j], xCur[j] + h);
          xm[j] = Math.max(lo[j], xCur[j] - h);
          const denom = xp[j] - xm[j];
          if (denom <= 1e-12) { J[j] = new Float64Array(mSub); continue; }
          const [tp, np] = unpack(xp);
          const [tm, nm] = unpack(xm);
          const rp = packMask(evalAllForward(cache, tp, np, mask), ids);
          const rm = packMask(evalAllForward(cache, tm, nm, mask), ids);
          const col = new Float64Array(mSub);
          for (let i = 0; i < mSub; i++) col[i] = (rp[i] - rm[i]) / denom;
          J[j] = col;
        }

        const H = new Float64Array(nParams * nParams);
        const grad = new Float64Array(nParams);
        for (let i = 0; i < nParams; i++) {
          let gi = priorPrec[i] * (xCur[i] - priorMean[i]);
          const Ji = J[i];
          for (let k = 0; k < mSub; k++) gi += Ji[k] * resCur[k];
          grad[i] = gi;
          for (let j = i; j < nParams; j++) {
            let hij = i === j ? priorPrec[i] : 0;
            const Jj = J[j];
            for (let k = 0; k < mSub; k++) hij += Ji[k] * Jj[k];
            H[i * nParams + j] = hij;
            H[j * nParams + i] = hij;
          }
        }

        let accepted = false;
        for (let attempt = 0; attempt < 8; attempt++) {
          const Hd = H.slice();
          for (let i = 0; i < nParams; i++) Hd[i * nParams + i] += lambda * Math.max(Hd[i * nParams + i], priorPrec[i]);
          const L = cholesky(Hd, nParams);
          if (!L) { lambda *= 10; continue; }
          const rhs = Float64Array.from(grad, (v) => -v);
          const step = cholSolve(L, rhs, nParams);
          const xTry = clamp(xCur.map((v, i) => v + step[i]));
          const [tt, nt] = unpack(xTry);
          const pTry = evalAllForward(cache, tt, nt, mask);
          const rTry = packMask(pTry, ids);
          const cTry = costOf(xTry, rTry);
          if (cTry < costCur) {
            const maxRel = Math.max(...xCur.map((v, i) => Math.abs(xTry[i] - v) / priorSd[i]));
            xCur = xTry; predCur = pTry; resCur = rTry; costCur = cTry;
            lambda = Math.max(1e-7, lambda * 0.35);
            accepted = true;
            if (maxRel < 1e-4) it = 999;
            break;
          }
          lambda *= 5;
        }
        if (!accepted) break;
      }
      return { x: xCur, pred: predCur, res: resCur, cost: costCur, mObs: mSub, iters: usedIters };
    }

    let fit = runLM(x, enabled, 22);
    // Fallback against sharp ECE X-mode plasma-cutoff ridges: warm up on smooth active diagnostics, then re-polish jointly
    if (fit.cost / Math.max(1, fit.mObs) > 2.0 && enabled.ece && activeIds.length > 1) {
      const smoothMask = { ...enabled, ece: false };
      const warm = runLM(x, smoothMask, 14);
      const retry = runLM(warm.x, enabled, 22);
      if (retry.cost < fit.cost) {
        retry.iters = fit.iters + warm.iters + retry.iters;
        fit = retry;
      }
    }
    let { x: xFinal, pred, res, cost, mObs, iters } = fit;
    x = xFinal;

    // Final exact Laplace posterior covariance Sigma = (J^T J + PriorPrec)^{-1} at MAP
    const Jf = new Array(nParams);
    for (let j = 0; j < nParams; j++) {
      const h = Math.min(scaleStep[j], 0.05 * (hi[j] - lo[j]));
      const xp = x.slice(), xm = x.slice();
      xp[j] = Math.min(hi[j], x[j] + h);
      xm[j] = Math.max(lo[j], x[j] - h);
      const denom = xp[j] - xm[j];
      const [tp, np] = unpack(xp), [tm, nm] = unpack(xm);
      const rp = packResiduals(evalAllForward(cache, tp, np, enabled));
      const rm = packResiduals(evalAllForward(cache, tm, nm, enabled));
      const col = new Float64Array(mObs);
      for (let i = 0; i < mObs; i++) col[i] = denom > 1e-12 ? (rp[i] - rm[i]) / denom : 0;
      Jf[j] = col;
    }
    const Hpost = new Float64Array(nParams * nParams);
    for (let i = 0; i < nParams; i++) {
      for (let j = i; j < nParams; j++) {
        let v = i === j ? priorPrec[i] : 0;
        for (let k = 0; k < mObs; k++) v += Jf[i][k] * Jf[j][k];
        Hpost[i * nParams + j] = v;
        Hpost[j * nParams + i] = v;
      }
    }
    const Lpost = cholesky(Hpost, nParams);
    const cov = Lpost ? cholInverse(Lpost, nParams) : new Float64Array(nParams * nParams);
    if (!Lpost) for (let i = 0; i < nParams; i++) cov[i * nParams + i] = 1 / priorPrec[i];

    // Information Gain (bits) = 0.5 * (log det(Hpost) - log det(Hprior)) / ln(2)
    const logDetPrior = priorPrec.reduce((s, p) => s + Math.log(p), 0);
    const logDetPost = Lpost ? cholLogDet(Lpost, nParams) : logDetPrior;
    const infoGainBits = Math.max(0, 0.5 * (logDetPost - logDetPrior) / Math.LN2);

    // Parameter summary table (7 shared physics parameters + optional 2 nuisance calibrations)
    const allMeta = calibrate
      ? [...PARAM_META, { key: 'gainTS', label: 'g_TS', unit: '', min: 0.6, max: 1.4 }, { key: 'effN', label: 'η_N', unit: '', min: 0.5, max: 1.5 }]
      : PARAM_META;
    const truthAll = calibrate ? [...thetaTrue, ...nuisTrue] : thetaTrue;
    const parameters = allMeta.map((m, i) => {
      const mean = x[i];
      const sd = Math.sqrt(Math.max(0, cov[i * nParams + i]));
      const shrink = 100 * (1 - Math.min(1, sd / priorSd[i]));
      return {
        key: m.key, label: m.label, unit: m.unit,
        truth: truthAll[i], mean, sd,
        lo: mean - 1.96 * sd, hi: mean + 1.96 * sd,
        priorMean: priorMean[i], priorSd: priorSd[i],
        shrinkPct: Math.max(0, shrink),
        zError: sd > 0 ? (mean - truthAll[i]) / sd : 0,
      };
    });

    // Correlation matrix
    const corr = [];
    for (let i = 0; i < nParams; i++) {
      const row = [];
      const si = Math.sqrt(Math.max(1e-30, cov[i * nParams + i]));
      for (let j = 0; j < nParams; j++) {
        const sj = Math.sqrt(Math.max(1e-30, cov[j * nParams + j]));
        row.push(Math.max(-1, Math.min(1, cov[i * nParams + j] / (si * sj))));
      }
      corr.push(row);
    }

    // Reconstructed radial profiles with 95% credible bands propagated from full Laplace covariance!
    const psiGrid = Array.from({ length: 41 }, (_, i) => i / 40);
    function profBand(name, fn, idxList) {
      return psiGrid.map((psi) => {
        const truthVal = fn(psi, thetaTrue);
        const meanVal = fn(psi, x);
        // Delta-method variance: g^T Cov g
        const grad = new Float64Array(nParams);
        for (const j of idxList) {
          const h = Math.max(1e-5, 1e-4 * Math.max(Math.abs(x[j]), 0.1));
          const xp = x.slice(); xp[j] += h;
          const xm = x.slice(); xm[j] = Math.max(lo[j], x[j] - h);
          grad[j] = (fn(psi, xp) - fn(psi, xm)) / Math.max(1e-12, xp[j] - xm[j]);
        }
        let v = 0;
        for (const a of idxList) for (const b of idxList) v += grad[a] * cov[a * nParams + b] * grad[b];
        const sd = Math.sqrt(Math.max(0, v));
        return { psi, truth: truthVal, mean: meanVal, lo: Math.max(name === 'v' ? -300 : 0, meanVal - 1.96 * sd), hi: meanVal + 1.96 * sd };
      });
    }
    const profiles = {
      ne: profBand('ne', (psi, th) => psi >= 1 ? 0 : th[0] * Math.pow(1 - psi, th[1]), [0, 1]),
      te: profBand('te', (psi, th) => psi >= 1 ? 0 : th[2] * Math.pow(1 - psi, th[4]), [2, 4]),
      ti: profBand('ti', (psi, th) => psi >= 1 ? 0 : th[3] * Math.pow(1 - psi, th[4]), [3, 4]),
      v:  profBand('v',  (psi, th) => psi >= 1 ? 0 : th[5] * Math.sqrt(1 - psi), [5]),
    };

    // Per-diagnostic chi2 / dof goodness of fit (also evaluates HELD-OUT disabled diagnostics!)
    const [thMap, nuMap] = unpack(x);
    const predAll = evalAllForward(cache, thMap, nuMap, allEnabled);
    const diagnostics = ['ts', 'ece', 'cxrs', 'bolo', 'sxr', 'neutron'].map((id) => {
      const p = predAll[id], o = obsAll[id], s = sigAll[id];
      let chi2 = 0, maxAbsZ = 0;
      for (let i = 0; i < p.length; i++) {
        const z = (o[i] - p[i]) / s[i];
        chi2 += z * z;
        if (Math.abs(z) > maxAbsZ) maxAbsZ = Math.abs(z);
      }
      return {
        id, used: !!enabled[id], nChannels: p.length,
        chi2, reducedChi2: chi2 / Math.max(1, p.length),
        maxAbsZ,
      };
    });

    return {
      device, catalog: catalogName,
      ip: cache.g.ip, bt: cache.g.bt || null, fvac: cache.fvac,
      iters, nObs: mObs, nParams, calibrate,
      infoGainBits,
      parameters, corr, profiles, diagnostics,
    };
  }

  // =========================================================================
  // 2. MULTI-DEVICE MAGNETIC GP FIELD & FLUX INVERSION (D6-joint MINERVA GP)
  // =========================================================================
  // Covariance kernel: k(x, x') = a^2 * [1 + exp(-||x - x'||^2 / (2 L^2))]
  // Operators: FL -> psi, BP(theta) -> (sin(theta) d/dR - cos(theta) d/dZ) psi / R
  function gpPairCov(s1, s2, invL2, includeConst) {
    const dr = s1.r - s2.r, dz = s1.z - s2.z;
    const g = Math.exp(-0.5 * (dr * dr + dz * dz) * invL2);
    const isP1 = s1.angle !== null && s1.angle !== undefined;
    const isP2 = s2.angle !== null && s2.angle !== undefined;
    if (!isP1 && !isP2) return (includeConst ? 1.0 : 0.0) + g;
    // Partial derivatives of g = exp(-0.5 * invL2 * ((r1-r2)^2 + (z1-z2)^2))
    const dgDr1 = -invL2 * dr * g, dgDz1 = -invL2 * dz * g;
    if (isP1 && !isP2) {
      return (Math.sin(s1.angle) * dgDr1 - Math.cos(s1.angle) * dgDz1) / s1.r;
    }
    if (!isP1 && isP2) {
      // d/dr2 = -d/dr1, d/dz2 = -d/dz1
      return (Math.sin(s2.angle) * (-dgDr1) - Math.cos(s2.angle) * (-dgDz1)) / s2.r;
    }
    // Second derivatives d^2 g / dx1 dx2
    const d2rr = invL2 * (1 - invL2 * dr * dr) * g;
    const d2zz = invL2 * (1 - invL2 * dz * dz) * g;
    const d2rz = -invL2 * invL2 * dr * dz * g;
    const sa1 = Math.sin(s1.angle), ca1 = Math.cos(s1.angle);
    const sa2 = Math.sin(s2.angle), ca2 = Math.cos(s2.angle);
    return (sa1 * sa2 * d2rr - sa1 * ca2 * d2rz - ca1 * sa2 * d2rz + ca1 * ca2 * d2zz) / (s1.r * s2.r);
  }

  function invertMagneticsGP({
    device,
    rSpan = 1.5,
    sensors,       // [{r, z, angle|null, value, name}]
    usedMask,      // boolean[]
    gridR,         // number[] (e.g. 25 pts)
    gridZ,         // number[] (e.g. 37 pts)
    evalTargets,   // optional [{r, z, angle|null, value, name}] for cross-layout validation
    includeConst = true,
  }) {
    const trainIdx = [];
    for (let i = 0; i < sensors.length; i++) if (usedMask[i]) trainIdx.push(i);
    if (trainIdx.length < 3) throw Error('Select at least 3 magnetic channels.');

    // Balanced subsampling: preserve proportional mix of probes & flux loops if dense (>140)
    let activeIdx = trainIdx;
    if (activeIdx.length > 140) {
      const pIdx = trainIdx.filter((i) => sensors[i].angle !== null && sensors[i].angle !== undefined);
      const lIdx = trainIdx.filter((i) => sensors[i].angle === null || sensors[i].angle === undefined);
      const maxLoops = Math.min(lIdx.length, Math.max(24, Math.round(140 * (lIdx.length / trainIdx.length))));
      const maxProbes = Math.min(pIdx.length, 140 - maxLoops);
      const pickEven = (arr, k) => {
        if (arr.length <= k) return arr;
        const out = [];
        for (let m = 0; m < k; m++) out.push(arr[Math.floor((m * arr.length) / k)]);
        return out;
      };
      activeIdx = pickEven(pIdx, maxProbes).concat(pickEven(lIdx, maxLoops));
    }
    const n = activeIdx.length;
    const train = activeIdx.map((i) => sensors[i]);
    const y = Float64Array.from(train, (s) => s.value);

    // Search hyperparameter grid (length scale L, noise ratio eta) maximizing exact log marginal likelihood
    const lRatios = [0.16, 0.25, 0.38, 0.58, 0.88, 1.35, 2.00];
    const etas = [0.001, 0.003, 0.01, 0.03, 0.08];
    let bestLml = -Infinity, bestCfg = null;

    for (const lr of lRatios) {
      const L = Math.max(0.08, rSpan * lr);
      const invL2 = 1 / (L * L);
      const Kbase = new Float64Array(n * n);
      for (let i = 0; i < n; i++) {
        for (let j = i; j < n; j++) {
          const v = gpPairCov(train[i], train[j], invL2, includeConst);
          Kbase[i * n + j] = v;
          Kbase[j * n + i] = v;
        }
      }
      for (const eta of etas) {
        const eta2 = eta * eta;
        const K = Kbase.slice();
        for (let i = 0; i < n; i++) {
          const diag = Math.max(Kbase[i * n + i], 1e-12);
          K[i * n + i] += eta2 * diag + 1e-9 * diag;
        }
        const chol = cholesky(K, n);
        if (!chol) continue;
        const alpha = cholSolve(chol, y, n);
        let quad = 0;
        for (let i = 0; i < n; i++) quad += y[i] * alpha[i];
        const a2 = Math.max(1e-16, quad / n);
        const lml = -0.5 * (n * Math.log(a2) + cholLogDet(chol, n) + n);
        if (lml > bestLml) {
          bestLml = lml;
          bestCfg = { L, invL2, eta, a2, chol, alpha, Kbase };
        }
      }
    }
    if (!bestCfg) throw Error('GP covariance matrix ill-conditioned.');

    const { L, invL2, eta, a2, chol, alpha, Kbase } = bestCfg;
    const sqrtA2 = Math.sqrt(a2);

    function predictPoint(pt) {
      const kStar = new Float64Array(n);
      for (let i = 0; i < n; i++) kStar[i] = gpPairCov(pt, train[i], invL2, includeConst);
      let mean = 0;
      for (let i = 0; i < n; i++) mean += kStar[i] * alpha[i];
      const v = cholSolve(chol, kStar, n);
      let red = 0;
      for (let i = 0; i < n; i++) red += kStar[i] * v[i];
      const kSelf = gpPairCov(pt, pt, invL2, includeConst);
      const noiseVar = eta * eta * Math.max(kSelf, 1e-12);
      const sd = sqrtA2 * Math.sqrt(Math.max(1e-14, kSelf - red + noiseVar));
      return { mean, sd };
    }

    // Reconstruct 2D psi(R,Z) and uncertainty sigma_psi(R,Z)
    const nr = gridR.length, nz = gridZ.length;
    const rMinG = gridR[0], rMaxG = gridR[nr - 1], zMinG = gridZ[0], zMaxG = gridZ[nz - 1];
    const rPad = 0.14 * (rMaxG - rMinG), zPad = 0.14 * (zMaxG - zMinG);
    const psiMap = new Array(nr * nz);
    const sdMap = new Array(nr * nz);
    const bpMap = new Array(nr * nz);
    let maxPsi = -Infinity, axIdx = Math.floor(nz / 2) * nr + Math.floor(nr / 2);
    for (let j = 0; j < nz; j++) {
      for (let i = 0; i < nr; i++) {
        const pt = { r: gridR[i], z: gridZ[j], angle: null };
        const p = predictPoint(pt);
        const idx = j * nr + i;
        psiMap[idx] = p.mean;
        sdMap[idx] = p.sd;
        const inCore = gridR[i] > rMinG + rPad && gridR[i] < rMaxG - rPad
          && gridZ[j] > zMinG + zPad && gridZ[j] < zMaxG - zPad;
        if (inCore && p.mean > maxPsi) { maxPsi = p.mean; axIdx = idx; }
      }
    }
    const dr = gridR[1] - gridR[0], dz = gridZ[1] - gridZ[0];
    for (let j = 0; j < nz; j++) {
      for (let i = 0; i < nr; i++) {
        const ip = Math.min(nr - 1, i + 1), im = Math.max(0, i - 1);
        const jp = Math.min(nz - 1, j + 1), jm = Math.max(0, j - 1);
        const dpsiDr = (psiMap[j * nr + ip] - psiMap[j * nr + im]) / ((ip - im) * dr);
        const dpsiDz = (psiMap[jp * nr + i] - psiMap[jm * nr + i]) / ((jp - jm) * dz);
        bpMap[j * nr + i] = Math.hypot(dpsiDr, dpsiDz) / Math.max(gridR[i], 1e-6);
      }
    }
    const axR = gridR[axIdx % nr], axZ = gridZ[Math.floor(axIdx / nr)];

    // Score holdout channels (either external evalTargets or unusedMask in current layout)
    const targets = evalTargets || sensors.filter((_, i) => !usedMask[i]);
    const evalRows = [];
    let bpErr = 0, bpN = 0, bpCov = 0, flErr = 0, flN = 0, flCov = 0;
    let bpRef2 = 0, bpErr2 = 0, flRef2 = 0, flErr2 = 0;
    let anomalies = 0;
    for (const s of targets) {
      const p = predictPoint(s);
      const absErr = Math.abs(p.mean - s.value);
      const z = absErr / Math.max(p.sd, 1e-12);
      const covered = z <= 1.96;
      if (!covered) anomalies++;
      const isProbe = s.angle !== null && s.angle !== undefined;
      if (isProbe) {
        bpErr += absErr; bpErr2 += absErr * absErr; bpRef2 += s.value * s.value; bpN++; if (covered) bpCov++;
      } else {
        flErr += absErr; flErr2 += absErr * absErr; flRef2 += s.value * s.value; flN++; if (covered) flCov++;
      }
      evalRows.push({
        name: s.name || (isProbe ? 'BP' : 'FL'),
        isProbe, r: s.r, z: s.z,
        truth: s.value, pred: p.mean, sd: p.sd, absErr,
        zScore: (s.value - p.mean) / Math.max(p.sd, 1e-12),
        covered,
      });
    }

    // Score training channels too (for full diagnostics)
    const trainStats = [];
    for (const s of train) {
      const p = predictPoint(s);
      trainStats.push({
        name: s.name || 'CH', isProbe: s.angle !== null && s.angle !== undefined,
        r: s.r, z: s.z, truth: s.value, pred: p.mean, sd: p.sd,
        zScore: (s.value - p.mean) / Math.max(p.sd, 1e-12),
      });
    }

    return {
      device, nTrain: n, nHoldout: targets.length,
      lengthScale_m: L, noiseRatio: eta, amplitude: sqrtA2, logMarginalLikelihood: bestLml,
      axis: { r: axR, z: axZ, psi: maxPsi },
      gridR, gridZ, psiMap, sdMap, bpMap,
      metrics: {
        bpMAE_mT: bpN ? (bpErr / bpN) * 1000 : null,
        bpRelL2Pct: bpRef2 > 0 ? 100 * Math.sqrt(bpErr2 / bpRef2) : null,
        bpCoverage95: bpN ? (100 * bpCov) / bpN : null,
        bpCount: bpN,
        flMAE_mWb: flN ? (flErr / flN) * 1000 : null,
        flRelL2Pct: flRef2 > 0 ? 100 * Math.sqrt(flErr2 / flRef2) : null,
        flCoverage95: flN ? (100 * flCov) / flN : null,
        flCount: flN,
        anomalies,
      },
      evalRows: evalRows.slice(0, 120),
      trainStats: trainStats.slice(0, 60),
    };
  }

  // =========================================================================
  // 3. MULTI-DEVICE AXISYMMETRIC CURRENT DENSITY TOMOGRAPHY (Green's GP)
  // =========================================================================
  const tomoCache = new Map();

  function buildTomoCells(catalogName, device) {
    const key = catalogName + '::' + device;
    if (tomoCache.has(key)) return tomoCache.get(key);
    const g = getStaticRecord(catalogName, device);
    const { r, z, shape, psi, ip } = g;
    const nr = r.length, nz = z.length;
    const dr = r[1] - r[0], dz = z[1] - z[0];

    // Extract discrete plasma current density Jphi = -Delta* psi / (mu0 * R) inside core (shape > 0)
    // Subsample onto a clean ~140-cell tomography basis strictly covering the core plasma!
    const core = [];
    let jMax = 0;
    for (let j = 1; j < nz - 1; j++) {
      for (let i = 1; i < nr - 1; i++) {
        const idx = j * nr + i;
        if (shape[idx] <= 0.02) continue;
        // Exact discrete Grad-Shafranov operator on interior
        const lap = (psi[idx + 1] - 2 * psi[idx] + psi[idx - 1]) / (dr * dr)
          + (psi[idx + nr] - 2 * psi[idx] + psi[idx - nr]) / (dz * dz)
          - (psi[idx + 1] - psi[idx - 1]) / (2 * r[i] * dr);
        const jphi = Math.max(0, -lap / (MU0 * r[i]));
        if (jphi > jMax) jMax = jphi;
        core.push({ r: r[i], z: z[j], shape: shape[idx], jphi });
      }
    }
    // Use smooth profile fallback if discrete Laplacian hits boundary artifact
    let rawSum = core.reduce((s, c) => s + c.jphi, 0);
    if (rawSum <= 0) {
      for (const c of core) c.jphi = Math.pow(c.shape, 1.5);
    }

    // Subsample to ~110 crisp equal-area plasma cells for instant <120ms Cholesky tomography
    const step = Math.max(1, Math.round(Math.sqrt(core.length / 110)));
    const cells = [];
    const seen = new Set();
    for (let k = 0; k < core.length; k++) {
      const c = core[k];
      const bi = Math.round((c.r - r[0]) / (dr * step));
      const bj = Math.round((c.z - z[0]) / (dz * step));
      const bk = bi + ',' + bj;
      if (seen.has(bk)) continue;
      seen.add(bk);
      cells.push({ r: c.r, z: c.z, jphi: c.jphi });
    }
    const cellArea = dr * dz * step * step;
    const sumJ = cells.reduce((s, c) => s + c.jphi * cellArea, 0);
    const scaleIp = (ip * 1000) / Math.max(sumJ, 1e-30);
    for (const c of cells) c.jTruthMA = (c.jphi * scaleIp) / 1e6; // MA/m^2

    const entry = { g, cells, cellArea, ipTrue_kA: ip };
    tomoCache.set(key, entry);
    return entry;
  }

  function invertCurrentTomo({
    catalog: catalogName = 'open21',
    device = 'ITER',
    sensors,          // [{r, z, angle|null, name}]
    usedMask,         // boolean[]
    priorScale = 1.0,
    corrRatio = 0.42,
    noiseRel = 0.015,
    seed = 42,
  }) {
    const tc = buildTomoCells(catalogName, device);
    const { cells, cellArea, ipTrue_kA, g } = tc;
    const nc = cells.length;
    if (nc < 4) throw Error('Too few plasma cells for tomography.');

    // Balanced subsampling preserving both magnetic probes and flux loops (up to 96 channels)
    let sensIdx = sensors.map((_, i) => i).filter((i) => usedMask ? usedMask[i] : true);
    if (sensIdx.length === 0) throw Error('Select at least one magnetic sensor.');
    if (sensIdx.length > 96) {
      const pIdx = sensIdx.filter((i) => sensors[i].angle !== null && sensors[i].angle !== undefined);
      const lIdx = sensIdx.filter((i) => sensors[i].angle === null || sensors[i].angle === undefined);
      const maxLoops = Math.min(lIdx.length, Math.max(16, Math.round(96 * (lIdx.length / sensIdx.length))));
      const maxProbes = Math.min(pIdx.length, 96 - maxLoops);
      const pickEven = (arr, k) => {
        if (arr.length <= k) return arr;
        const out = [];
        for (let m = 0; m < k; m++) out.push(arr[Math.floor((m * arr.length) / k)]);
        return out;
      };
      sensIdx = pickEven(pIdx, maxProbes).concat(pickEven(lIdx, maxLoops));
    }
    const active = sensIdx.map((i) => sensors[i]);
    const ns = active.length;

    // Build exact axisymmetric Green's forward operator H (ns x nc) mapping J_MA -> sensor reading
    const H = new Float64Array(ns * nc);
    for (let i = 0; i < ns; i++) {
      const s = active[i];
      for (let c = 0; c < nc; c++) {
        H[i * nc + c] = greenSensor(s.r, s.z, s.angle, cells[c].r, cells[c].z) * cellArea * 1e6;
      }
    }

    // Synthetic background-subtracted plasma-only readings (exact forward consistency!)
    const jTruth = Float64Array.from(cells, (c) => c.jTruthMA);
    const truthSig = new Float64Array(ns);
    let maxProbe = 1e-6, maxLoop = 1e-6;
    for (let i = 0; i < ns; i++) {
      let y = 0;
      for (let c = 0; c < nc; c++) y += H[i * nc + c] * jTruth[c];
      truthSig[i] = y;
      if (active[i].angle !== null && active[i].angle !== undefined) maxProbe = Math.max(maxProbe, Math.abs(y));
      else maxLoop = Math.max(maxLoop, Math.abs(y));
    }
    const rand = mulberry32(seed);
    const sigma = new Float64Array(ns);
    const obs = new Float64Array(ns);
    for (let i = 0; i < ns; i++) {
      const isP = active[i].angle !== null && active[i].angle !== undefined;
      sigma[i] = noiseRel * (isP ? maxProbe : maxLoop);
      obs[i] = truthSig[i] + sigma[i] * rand();
    }

    // Squared-exponential Gaussian process prior over Jphi(R, Z)
    const rMin = Math.min(...cells.map((c) => c.r)), rMax = Math.max(...cells.map((c) => c.r));
    const zMin = Math.min(...cells.map((c) => c.z)), zMax = Math.max(...cells.map((c) => c.z));
    const Lc = Math.max(0.05, corrRatio * Math.max(rMax - rMin, zMax - zMin));
    const inv2L2 = 1 / (2 * Lc * Lc);
    const jRMS = Math.sqrt(jTruth.reduce((s, v) => s + v * v, 0) / nc);
    const priorSd2 = (priorScale * Math.max(0.05, jRMS * 1.15)) ** 2;

    const K = new Float64Array(nc * nc);
    for (let a = 0; a < nc; a++) {
      for (let b = a; b < nc; b++) {
        const d2 = (cells[a].r - cells[b].r) ** 2 + (cells[a].z - cells[b].z) ** 2;
        const v = priorSd2 * Math.exp(-d2 * inv2L2);
        K[a * nc + b] = v;
        K[b * nc + a] = v;
      }
    }

    // Compute K H^T (nc x ns) and S = H K H^T + diag(sigma^2) (ns x ns)
    const KHt = new Float64Array(nc * ns);
    for (let a = 0; a < nc; a++) {
      for (let i = 0; i < ns; i++) {
        let s = 0;
        for (let b = 0; b < nc; b++) s += K[a * nc + b] * H[i * nc + b];
        KHt[a * ns + i] = s;
      }
    }
    const S = new Float64Array(ns * ns);
    for (let i = 0; i < ns; i++) {
      for (let j = i; j < ns; j++) {
        let v = i === j ? sigma[i] * sigma[i] : 0;
        for (let a = 0; a < nc; a++) v += H[i * nc + a] * KHt[a * ns + j];
        S[i * ns + j] = v;
        S[j * ns + i] = v;
      }
    }
    const L = cholesky(S, ns);
    if (!L) throw Error('Tomography covariance matrix not positive definite.');
    const alpha = cholSolve(L, obs, ns);

    // Posterior mean jMean = K H^T alpha and posterior variance diag(K - K H^T S^{-1} H K)
    const jMean = new Float64Array(nc);
    const jSd = new Float64Array(nc);
    const colBuf = new Float64Array(ns);
    let err2 = 0, ref2 = 0, ipMeanMA = 0, ipR = 0, ipZ = 0;
    for (let a = 0; a < nc; a++) {
      let mu = 0;
      for (let i = 0; i < ns; i++) {
        const w = KHt[a * ns + i];
        colBuf[i] = w;
        mu += w * alpha[i];
      }
      const v = cholSolve(L, colBuf, ns);
      let red = 0;
      for (let i = 0; i < ns; i++) red += colBuf[i] * v[i];
      jMean[a] = mu;
      jSd[a] = Math.sqrt(Math.max(0, K[a * nc + a] - red));
      err2 += (mu - jTruth[a]) ** 2;
      ref2 += jTruth[a] ** 2;
      ipMeanMA += mu * cellArea;
      ipR += mu * cellArea * cells[a].r;
      ipZ += mu * cellArea * cells[a].z;
    }

    // Total plasma current posterior SD = sqrt(1^T Cov_post 1) * cellArea * 1000 [kA]
    const onesK = new Float64Array(nc);
    const hK1 = new Float64Array(ns);
    let priorVarIp = 0;
    for (let a = 0; a < nc; a++) {
      let s = 0;
      for (let b = 0; b < nc; b++) s += K[a * nc + b];
      onesK[a] = s;
      priorVarIp += s;
    }
    for (let i = 0; i < ns; i++) {
      let s = 0;
      for (let a = 0; a < nc; a++) s += H[i * nc + a] * onesK[a];
      hK1[i] = s;
    }
    const vIp = cholSolve(L, hK1, ns);
    let ipRed = 0;
    for (let i = 0; i < ns; i++) ipRed += hK1[i] * vIp[i];
    const ipSd_kA = Math.sqrt(Math.max(0, priorVarIp - ipRed)) * cellArea * 1000;
    const ipMean_kA = ipMeanMA * 1000;

    // Channel predictions & z-scores
    const channels = [];
    for (let i = 0; i < ns; i++) {
      let pred = 0;
      for (let a = 0; a < nc; a++) pred += H[i * nc + a] * jMean[a];
      const isP = active[i].angle !== null && active[i].angle !== undefined;
      const scale = isP ? 1000 : 1000;
      channels.push({
        name: active[i].name || (isP ? 'BP' : 'FL'),
        isProbe: isP,
        unit: isP ? 'mT' : 'mWb/rad',
        obs: obs[i] * scale,
        pred: pred * scale,
        sigma: sigma[i] * scale,
        zScore: (obs[i] - pred) / sigma[i],
      });
    }

    return {
      device, catalog: catalogName,
      nCells: nc, nSensors: ns, cellArea, corrLength_m: Lc,
      ipTrue_kA, ipMean_kA, ipSd_kA,
      centroidR: Math.abs(ipMeanMA) > 1e-12 ? ipR / ipMeanMA : g.axis[0],
      centroidZ: Math.abs(ipMeanMA) > 1e-12 ? ipZ / ipMeanMA : g.axis[1],
      nrmsePct: ref2 > 0 ? 100 * Math.sqrt(err2 / ref2) : 0,
      cells: cells.map((c, a) => ({ r: c.r, z: c.z, truth: c.jTruthMA, mean: jMean[a], sd: jSd[a] })),
      channels: channels.slice(0, 48),
      jMax: Math.max(...jTruth, ...jMean, 1e-4),
      sdMax: Math.max(...jSd, 1e-4),
    };
  }

  // =========================================================================
  // 4. BAYESIAN D-OPTIMAL SENSOR PLACEMENT (Active Experimental Design)
  // =========================================================================
  function invertOptimalDesign({
    device,
    wall,             // [[r, z], ...]
    existing = [],    // [{r, z, angle|null}]
    candidates = [],  // [{r, z, angle|null}]
    kAdd = 8,
    rSpan = 1.5,
  }) {
    if (candidates.length === 0) throw Error('No candidate locations provided.');
    const L = Math.max(0.10, rSpan * 0.35);
    const invL2 = 1 / (L * L);
    const eta2 = 0.08 * 0.08;

    // Evenly subsample existing sensors across the full poloidal perimeter so no artificial blind spot is created
    let cur = existing;
    if (cur.length > 60) {
      const pArr = cur.filter((s) => s.angle !== null && s.angle !== undefined);
      const lArr = cur.filter((s) => s.angle === null || s.angle === undefined);
      const maxL = Math.min(lArr.length, Math.max(12, Math.round(60 * (lArr.length / cur.length))));
      const maxP = Math.min(pArr.length, 60 - maxL);
      const pickEven = (arr, k) => {
        if (arr.length <= k) return arr;
        const out = [];
        for (let m = 0; m < k; m++) out.push(arr[Math.floor((m * arr.length) / k)]);
        return out;
      };
      cur = pickEven(pArr, maxP).concat(pickEven(lArr, maxL));
    }
    const cand = candidates.slice(0, 64);
    const nC = cand.length;
    const pool = cur.concat(cand);
    const nTot = pool.length;
    const K = new Float64Array(nTot * nTot);
    for (let i = 0; i < nTot; i++) {
      for (let j = i; j < nTot; j++) {
        const v = gpPairCov(pool[i], pool[j], invL2, true);
        K[i * nTot + j] = v;
        K[j * nTot + i] = v;
      }
    }
    // Condition on existing sensors first
    for (let e = 0; e < cur.length; e++) {
      const varE = K[e * nTot + e] + eta2 * Math.max(K[e * nTot + e], 1e-12);
      if (varE <= 1e-15) continue;
      const invV = 1 / varE;
      for (let i = cur.length; i < nTot; i++) {
        const ki = K[i * nTot + e];
        for (let j = i; j < nTot; j++) {
          const val = K[i * nTot + j] - ki * K[j * nTot + e] * invV;
          K[i * nTot + j] = val;
          K[j * nTot + i] = val;
        }
      }
    }

    // Greedy mutual-information (D-optimal) maximization: pick candidate with largest predictive variance ratio
    const chosen = [];
    const used = new Uint8Array(nC);
    let totalBits = 0;
    for (let step = 0; step < Math.min(kAdd, nC); step++) {
      let bestC = -1, bestGain = -1;
      for (let c = 0; c < nC; c++) {
        if (used[c]) continue;
        const idx = cur.length + c;
        const vPost = Math.max(0, K[idx * nTot + idx]);
        const noiseV = eta2 * Math.max(gpPairCov(cand[c], cand[c], invL2, true), 1e-12);
        const gainBits = 0.5 * Math.log(1 + vPost / noiseV) / Math.LN2;
        if (gainBits > bestGain) { bestGain = gainBits; bestC = c; }
      }
      if (bestC < 0) break;
      used[bestC] = 1;
      totalBits += bestGain;
      chosen.push({
        rank: step + 1,
        r: cand[bestC].r,
        z: cand[bestC].z,
        angle: cand[bestC].angle ?? null,
        isProbe: cand[bestC].angle !== null && cand[bestC].angle !== undefined,
        gainBits: bestGain,
        cumBits: totalBits,
      });
      // Schur-update remaining candidates
      const pIdx = cur.length + bestC;
      const noiseV = eta2 * Math.max(gpPairCov(cand[bestC], cand[bestC], invL2, true), 1e-12);
      const invV = 1 / (Math.max(0, K[pIdx * nTot + pIdx]) + noiseV);
      for (let i = cur.length; i < nTot; i++) {
        const ki = K[i * nTot + pIdx];
        for (let j = i; j < nTot; j++) {
          const val = K[i * nTot + j] - ki * K[j * nTot + pIdx] * invV;
          K[i * nTot + j] = val;
          K[j * nTot + i] = val;
        }
      }
    }

    return { device, totalBits, lengthScale_m: L, nExisting: cur.length, recommendations: chosen };
  }

  globalThis.inversionEngine = {
    invertAllDiagnostics,
    invertMagneticsGP,
    invertCurrentTomo,
    invertOptimalDesign,
  };
})();
