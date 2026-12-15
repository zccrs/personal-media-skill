"""多集交叉比对找 OP/ED 共识区间。
放宽 Hamming 容差并允许小间隙，取多数集都出现的最长公共段。
"""
import struct, os, subprocess, json, collections, sys, glob, time

FRAME = 0.128
CACHE = "~/.hermes/cache/scratch/fp_cache"
os.makedirs(CACHE, exist_ok=True)

def load(p):
    b = open(p, "rb").read()
    return list(struct.unpack("<" + "I" * (len(b) // 4), b))

def fp(path, tail=False, dur=300):
    key = str(abs(hash((path, tail, dur)))) + ".raw"
    out = os.path.join(CACHE, key)
    if os.path.exists(out) and os.path.getsize(out) > 100:
        return load(out)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
    if tail:
        cmd += ["-sseof", f"-{dur}"]
    else:
        cmd += ["-t", str(dur)]
    cmd += ["-i", path, "-map", "0:a:0", "-f", "chromaprint",
            "-fp_format", "raw", out, "-y"]
    try:
        subprocess.run(cmd, capture_output=True, timeout=180)
    except subprocess.TimeoutExpired:
        return []
    return load(out) if os.path.exists(out) else []

def runs(A, B, tol=8, minlen=60, gap=6):
    """找所有足够长的公共段，允许最多 gap 帧不匹配"""
    idx = collections.defaultdict(list)
    for j, v in enumerate(B):
        idx[v].append(j)
    found = []
    seen = set()
    for i, v in enumerate(A):
        for j in idx.get(v, ()):
            if (i, j) in seen:
                continue
            k = bad = 0
            while i + k < len(A) and j + k < len(B):
                if bin(A[i + k] ^ B[j + k]).count("1") <= tol:
                    bad = 0
                else:
                    bad += 1
                    if bad > gap:
                        k -= bad
                        break
                seen.add((i + k, j + k))
                k += 1
            if k >= minlen:
                found.append((i, j, k))
    found.sort(key=lambda x: -x[2])
    return found[:3]

if __name__ == "__main__":
    files = sys.argv[1:]
    fps = [fp(f) for f in files]
    print("指纹集数:", len(fps), "帧数:", [len(x) for x in fps])
    for a in range(len(fps)):
        for b in range(a + 1, len(fps)):
            if not fps[a] or not fps[b]:
                continue
            rs = runs(fps[a], fps[b])
            for i, j, k in rs[:1]:
                print(f"  E{a+1}↔E{b+1}: A {i*FRAME:6.1f}–{(i+k)*FRAME:6.1f}s "
                      f"B {j*FRAME:6.1f}–{(j+k)*FRAME:6.1f}s 长 {k*FRAME:5.1f}s")