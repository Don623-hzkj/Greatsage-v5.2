/**
 * Condition a zero-mean Gaussian process on a selection of magnetic channels.
 * Observations follow data.channels in mT or mWb/rad. The prior scale multiplies
 * the SD, leaving the correlation lengths and absolute sensor noise unchanged.
 * Every channel (including nominal holdouts) is controlled by the supplied mask.
 */
function solveTomography(data, observations, used, priorScale = 1) {
    const {channels, conditioning: cov} = data;
    if (!channels.length || observations?.length !== channels.length || used?.length !== channels.length ||
        !Array.from(channels).every((c, i) => Number.isFinite(observations[i]) && typeof used[i] === 'boolean' &&
          Number.isFinite(c?.noise) && c.noise>0 && c.noise**2>0 && Number.isFinite(c.noise**2))) {
        throw new TypeError('Supply one finite observation and Boolean selection per channel.');
    }
    const vector = row => row?.length===channels.length && Array.from(row).every(Number.isFinite);
    if (cov.signal_cov.length!==channels.length || !Array.from(cov.signal_cov).every(vector) ||
        !vector(cov.ip_cross) || cov.cell_cross.length!==cov.prior_diag.length ||
        !Array.from(cov.cell_cross).every(vector) || data.truth.length!==data.z.length ||
        !data.truth.length || !Array.from(data.truth).every(row=>row?.length===data.r.length))
        throw RangeError('层析网格或协方差矩阵的维度、数值无效。');
    for(let i=0;i<channels.length;i++) for(let j=0;j<i;j++){
        const a=cov.signal_cov[i][j],b=cov.signal_cov[j][i];
        if(Math.abs(a-b)>1e-10*Math.max(1,Math.abs(a),Math.abs(b)))
            throw RangeError('层析信号协方差矩阵不对称。');
    }
    const scale2 = priorScale * priorScale;
    if (!Number.isFinite(priorScale) || priorScale < 0 || !Number.isFinite(scale2)) {
        throw new RangeError('The prior SD scale must be finite and non-negative.');
    }

    // Cholesky factor of H K Hᵀ + noise covariance for the selected channels.
    const active = channels.map((_, i) => i).filter(i => used[i]);
    const size = active.length;
    const lower = Array.from({length: size}, () => new Float64Array(size));
    for (let i = 0; i < size; i++) {
        const row = active[i];
        for (let j = 0; j <= i; j++) {
            let term = scale2 * cov.signal_cov[row][active[j]];
            if (i === j) term += channels[row].noise ** 2;
            for (let k = 0; k < j; k++) term -= lower[i][k] * lower[j][k];
            if (!Number.isFinite(term) || (i === j && !(term > 0))) {
                throw new RangeError('Invalid observation covariance.');
            }
            lower[i][j] = i === j ? Math.sqrt(term) : term / lower[j][j];
        }
    }

    function whiten(values, factor, output) {
        for (let i = 0; i < size; i++) {
            let value = factor * values[active[i]];
            for (let j = 0; j < i; j++) value -= lower[i][j] * output[j];
            output[i] = value / lower[i][i];
        }
    }

    const whitenedData = new Float64Array(size);
    const weights = new Float64Array(size);
    whiten(observations, 1, whitenedData);

    // A single scalar Gaussian update applies to a cell, a probe or total Ip.
    function posterior(cross, priorVariance, extraVariance = 0) {
        if (!Number.isFinite(priorVariance) || priorVariance < 0)
            throw RangeError('层析先验方差无效。');
        whiten(cross, scale2, weights);
        let estimate = 0;
        let variance = scale2 * priorVariance;
        for (let i = 0; i < size; i++) {
            estimate += weights[i] * whitenedData[i];
            variance -= weights[i] ** 2;
        }
        const sd=Math.sqrt(Math.max(0,variance)+extraVariance);
        if(!Number.isFinite(estimate) || !Number.isFinite(sd) ||
           variance < -1e-10*scale2*priorVariance)
            throw RangeError('层析后验数值异常，请检查观测及协方差。');
        return [estimate,sd];
    }

    const mean = [];
    const sd = [];
    let cell = 0;
    let errorSquared = 0;
    let truthSquared = 0;
    for (const row of data.truth) {
        const means = Array(row.length).fill(null);
        const deviations = Array(row.length).fill(null);
        for (let col = 0; col < row.length; col++) {
            if (row[col] === null) continue;
            if (!Number.isFinite(row[col]) || cell>=cov.prior_diag.length)
                throw RangeError('层析参考图缺失或掩码不匹配。');
            [means[col], deviations[col]] = posterior(cov.cell_cross[cell], cov.prior_diag[cell]);
            errorSquared += (means[col] - row[col]) ** 2;
            truthSquared += row[col] ** 2;
            cell++;
        }
        mean.push(means);
        sd.push(deviations);
    }
    if (cell!==cov.prior_diag.length || !(truthSquared>0) || !Number.isFinite(truthSquared) ||
        !Number.isFinite(errorSquared/truthSquared))
        throw RangeError('层析参考图、掩码或相对误差无效。');
    const [ip, ip_sd] = posterior(cov.ip_cross, cov.ip_var);
    const pred = [];
    const pred_sd = [];
    const zscore = [];
    for (const [i, channel] of channels.entries()) {
        const row = cov.signal_cov[i];
        // Predict a new noisy reading, including the detector variance once.
        [pred[i], pred_sd[i]] = posterior(row, row[i], channel.noise ** 2);
        zscore[i] = (observations[i] - pred[i]) / pred_sd[i];
        if (!Number.isFinite(zscore[i])) throw RangeError('层析预测残差超出数值范围。');
    }
    return {
        mean, sd, ip, ip_sd, nrmse: Math.sqrt(errorSquared / truthSquared),
        pred, pred_sd, used: Array.from(used), zscore,
    };
}
