"""Tests for the D6 archive and its linear observation model."""
import contextlib
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import joint

G = np.array([[1.2, .11, np.nan], [1.5, -.22, 0.0],
              [.8, .3, np.pi/2], [1.8, -.05, -.4], [1.9, .4, np.nan]])


def finite_covariance(g, length, h=1.e-4):
    # Approximate each probe by centred coordinate differences on the flux kernel.
    points = []
    A = np.zeros((len(g), 4*len(g)))
    for i, (r, z, a) in enumerate(g):
        first = len(points)
        if np.isnan(a):
            points.append([r,z])
            A[i,first] = 1
        else:
            points.extend([[r+h,z], [r-h,z], [r,z+h], [r,z-h]])
            A[i,first:first+4] = np.array([np.sin(a), -np.sin(a), -np.cos(a), np.cos(a)])/(2*h*r)
    X = np.asarray(points)
    K = 1 + np.exp(-np.sum((X[:,None]-X[None,:])**2, axis=-1)/(2*length**2))
    A = A[:,:len(points)]
    return A@K@A.T


def read(path):
    with path.open(encoding='utf-8') as f:
        return list(csv.DictReader(f))


class TestJoint(unittest.TestCase):
    def test_operators(self):
        K = joint.cov(G, G, .74)
        np.testing.assert_allclose(K, finite_covariance(G, .74), atol=3e-7)
        np.testing.assert_allclose(np.diag(K), joint.variance(G,.74))
        flipped = G.copy()
        flipped[:,2] += np.pi
        signs = np.where(np.isnan(G[:,2]), 1., -1.)
        np.testing.assert_allclose(joint.cov(flipped,G,.74), signs[:,None]*K, atol=1e-12)

    def test_conditioning(self):
        obs = joint.sample(G,.52,.03,.06,8,26)
        src = G[:3]
        dest = G[3:]
        model = joint.fit(src,obs[:3],np.ptp(src[:,0]))
        mu, sd = model.predict(dest)
        C = joint.cov(G,G,model.length)
        C += np.diag(np.diag(C))*model.noise**2
        C *= model.amp2
        gain = np.linalg.solve(C[:3,:3],C[:3,3:]).T
        np.testing.assert_allclose(mu, gain@obs[:3], atol=1e-12)
        np.testing.assert_allclose(sd**2, np.diag(C[3:,3:]-gain@C[:3,3:]), atol=1e-12)

    def test_archive(self):
        archive = joint.BASE/'D6-archive-30.csv'
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            out = Path(tmp)
            joint.run(archive,out)
            manifest = json.loads((out/'manifest.json').read_text())
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(),manifest['input_sha256'])
            self.assertEqual((manifest['devices'],manifest['layouts'],manifest['frames']),(10,30,51))
            channels = read(out/'channels.csv')
            self.assertTrue(all(float(r['distance_m']) >= .02 and r['src']!=r['target'] for r in channels))
            self.assertEqual(len(read(out/'hyperparameters.csv')),90)
            summary = read(out/'summary.csv')
            for kind,expected,n,valid in [('BP',2316,4114,59),('FL',480,812,56)]:
                row = next(s for s in summary if s['device']=='ALL' and s['type']==kind)
                scored = [r for r in channels if r['channel'].startswith(kind)]
                self.assertEqual(len(scored), n)
                self.assertEqual(int(row['exclusions'])+n, 2*expected)
                self.assertEqual(int(row['pairs']),valid)
                self.assertEqual(int(row['empty_pairs']),60-valid)
                for model in ('same','joint'):
                    vals = np.array([float(r[model+'_mae']) for r in scored])
                    self.assertAlmostEqual(vals.mean()*1000, float(row[model+'_mae_channel_weighted']))


if __name__ == '__main__':
    unittest.main()
