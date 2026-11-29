# Synthetic latency of embedded storage ops: 10 tenants x 2,000 facts (20k total), 768-d, ~6 edges/entity.
import os
import random
import sqlite3
import statistics as st
import time

import numpy as np
import scipy.sparse as sp
import sqlite_vec

random.seed(0)
rng = np.random.default_rng(0)
T, NF, NE, D = 10, 2000, 400, 768
if os.path.exists("lat.db"):
    os.remove("lat.db")
db = sqlite3.connect("lat.db")
db.enable_load_extension(True)
sqlite_vec.load(db)
db.enable_load_extension(False)
db.executescript("""
pragma journal_mode=wal; pragma synchronous=normal;
create table fact(id integer primary key, tenant text, text text, ts real);
create virtual table fact_fts using fts5(text, tenant unindexed, content='fact', content_rowid='id');
create table edge(tenant text, src integer, dst integer, rel text, w real);
create index edge_src on edge(tenant, src);
create table mention(tenant text, entity integer, fact integer);
create index mention_e on mention(tenant, entity);
create virtual table fact_vec using vec0(tenant text partition key, emb float[768]);
""")
words = [f"w{i}" for i in range(5000)]
vecs = rng.standard_normal((T * NF, D)).astype(np.float32)
vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
fid = 0
for t in range(T):
    for i in range(NF):
        fid += 1
        txt = " ".join(random.choices(words, k=20))
        db.execute("insert into fact values(?,?,?,?)", (fid, f"t{t}", txt, time.time() - random.random() * 3e7))
        db.execute("insert into fact_fts(rowid,text,tenant) values(?,?,?)", (fid, txt, f"t{t}"))
        db.execute("insert into fact_vec(rowid,tenant,emb) values(?,?,?)", (fid, f"t{t}", vecs[fid - 1].tobytes()))
        for e in random.sample(range(NE), 2):
            db.execute("insert into mention values(?,?,?)", (f"t{t}", e, fid))
    for e in range(NE):
        for d in random.sample(range(NE), 6):
            db.execute("insert into edge values(?,?,?,?,?)", (f"t{t}", e, d, "rel", random.random()))
db.commit()


def bench(name, fn, n=200):
    for _ in range(5):
        fn()
    xs = []
    for _ in range(n):
        a = time.perf_counter()
        fn()
        xs.append((time.perf_counter() - a) * 1000)
    xs.sort()
    print(f"{name:60s} p50={st.median(xs):6.2f}ms p95={xs[int(0.95 * n) - 1]:6.2f}ms")


q = vecs[123] + 0.1 * rng.standard_normal(D).astype(np.float32)
tenant_mat = vecs[:NF].copy()  # per-tenant in-RAM matrix
bench("numpy brute-force, 1 tenant (2k x 768) top-20", lambda: np.argpartition(-(tenant_mat @ q), 20)[:20])
bench("numpy brute-force, all 20k x 768 top-20", lambda: np.argpartition(-(vecs @ q), 20)[:20])
bench(
    "sqlite-vec vec0 KNN k=20, tenant partition (2k)",
    lambda: db.execute("select rowid,distance from fact_vec where emb match ? and k=20 and tenant='t0'", (q.tobytes(),)).fetchall(),
)
bench(
    "SQLite FTS5 bm25 top-20 (3-term OR query), tenant filter",
    lambda: db.execute(
        "select rowid, bm25(fact_fts) s from fact_fts where fact_fts match ? and tenant='t0' order by s limit 20", ("w10 OR w200 OR w3000",)
    ).fetchall(),
)
seeds = (1, 2, 3)
sql2 = """with h1 as (select dst n, w from edge where tenant='t0' and src in (?,?,?)),
h2 as (select e.dst n, h1.w*e.w*0.5 w from edge e join h1 on e.src=h1.n where e.tenant='t0')
select n, sum(w) from (select * from h1 union all select * from h2) group by n order by 2 desc limit 50"""
bench("SQLite 2-hop expansion from 3 seed entities (CTE)", lambda: db.execute(sql2, seeds).fetchall())
bench(
    "SQLite entity->facts join for 20 entities",
    lambda: db.execute("select fact from mention where tenant='t0' and entity in (%s)" % ",".join(map(str, range(20)))).fetchall(),
)
# in-RAM PPR over the tenant graph (HippoRAG-style), entities+facts as nodes
rows = db.execute("select src,dst,w from edge where tenant='t0'").fetchall()
men = db.execute("select entity,fact from mention where tenant='t0'").fetchall()
n = NE + NF
r = [a for a, _, _ in rows] + [e for e, _ in men] + [NE + f - 1 for _, f in men]
c = [b for _, b, _ in rows] + [NE + f - 1 for _, f in men] + [e for e, _ in men]
A = sp.csr_matrix((np.ones(len(r), dtype=np.float32), (r, c)), shape=(n, n))
deg = np.asarray(A.sum(1)).ravel()
deg[deg == 0] = 1
P = sp.diags(1 / deg) @ A
PT = P.T.tocsr()


def ppr(alpha=0.5, iters=20):
    s = np.zeros(n, np.float32)
    s[list(seeds)] = 1 / 3
    x = s.copy()
    for _ in range(iters):
        x = (1 - alpha) * s + alpha * (PT @ x)
    return np.argpartition(-x[NE:], 20)[:20]


bench(f"PPR power-iteration 20 iters, scipy CSR ({n} nodes, {A.nnz} edges)", ppr)
import networkx as nx  # noqa: E402  only for this last comparison

G = nx.from_scipy_sparse_array(A)
bench("networkx.pagerank personalized (same graph)", lambda: nx.pagerank(G, alpha=0.5, personalization={1: 1, 2: 1, 3: 1}, tol=1e-4), n=20)
print("db size MB", round(os.path.getsize("lat.db") / 1e6, 1))
