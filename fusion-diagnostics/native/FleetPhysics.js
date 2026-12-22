// Frame-zero static equilibrium evaluation per device (supports both T1-10 and Open-21 real tokamaks).
// Keep archive signals and the MAST-U single-machine calibration library outside this calculation.
function fleetStatic({id, device, params = {}, catalog: catalogName = 't1', nominal = false}) {
  if (!diagnosticSuite.ids.includes(id)) throw Error("Unknown synthetic diagnostic");
  const isOpen = catalogName === 'open21';
  const catalog = isOpen ? bundle.staticOpen21 : bundle.staticT1;
  if (!catalog) throw Error("Missing equilibrium catalog");
  if (device === undefined) {
    const keys = isOpen ? Object.keys(catalog) : Object.keys(catalog).sort();
    return {rows: keys.map(key => fleetStatic({id, device: key, params, catalog: catalogName, nominal}))};
  }
  if (!Object.hasOwn(catalog, device)) throw Error("Missing device equilibrium");
  const g = catalog[device];
  const {r, z, shape, points, sampleZ, axis, ip, fvac, paxis, frame, residual, source} = g;
  if (frame !== 0 || !(residual >= 0 && residual <= 1e-6 && Number.isFinite(residual))
      || !(ip > 0 && fvac > 0) || !z.includes(sampleZ) || points.length !== 6
      || shape.length !== r.length * z.length || !shape.every(x => x >= 0 && x <= 1 && Number.isFinite(x))
      || !(points.every((x, i) => x > r[0] && x <= r[r.length - 1] && (i === 0 || x > points[i - 1]))))
    throw Error("Invalid frame-zero equilibrium");
  const spatial = {r, z: z.map(value => value - sampleZ), shapes: [shape]};
  const effParams = (nominal && g.nominal) ? {...params, ...g.nominal, ip, fvac} : {...params, ip, fvac};
  const s = diagnosticSuite.plasma({ip: [ip], points, spatial}, effParams);
  if (!Number.isInteger(s.point) || s.point < 0 || s.point >= 6) throw Error("Invalid sample");
  // ECE explicitly traces the row nearest zero. Chord integrals and absolute
  // coordinates of all other instruments must keep the original Z origin.
  if (id !== "ece") s.z = z;
  const signal = diagnosticSuite.evaluate(id, s);
  const {x, truth, observed, sigma, fit, metrics, warning, channels, accessible, radius_m, R_m} = signal;
  if (x.length < 2 || ![x, truth, observed, sigma, fit].every(a => a.length === x.length && a.every(Number.isFinite)))
    throw Error("Invalid diagnostic signal");
  return {
    id, device, source, frame, ip, fvac, paxis, residual, axis, sampleZ, points, point: s.point,
    family: g.family || '', bt: g.bt || null, r0_ref: g.r0_ref || null,
    nominal: g.nominal || null, profileMode: (nominal && g.nominal) ? 'nominal' : 'shared',
    x, truth, observed, sigma, fit, metrics, warning, channels, accessible, radius_m, R_m
  };
}
