"""Compare Cloud telemetry versions using synthetic loopback-only workloads.

Run against a fresh, dedicated isolated Cloud Mode API/DB. For the baseline,
set PYTHONPATH to the Phase 5 checkout's backend and pass --variant baseline.
No real enrollment, creds or institutional records are used or printed.
"""
import argparse
import asyncio
from datetime import timedelta
from hashlib import sha256
import json
import math
import os
import secrets
import ssl
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psutil
from sqlalchemy import func, inspect, select, text

from app.config import get_settings
from app.database import SessionLocal
from app.models import (AgentCredential, CloudAgentReport, Computer, Diagnostic, DiagnosticState,
                        Laboratory, ResourceSample, ResourceSampleBucket, StaffLab)
from app.models.base import utc_now
from app.models.constants import DIAGNOSTIC_CHECK_NAMES
from app.services.cloud_access import create_cloud_staff

SCALES = (2, 10, 50, 100, 500)
ROUNDS = 20
SOFTWARE_COUNT = 120
CONCURRENCY = 8


def percentile(values, fraction):
    return sorted(values)[max(0, math.ceil(len(values)*fraction)-1)]


def db_size():
    with SessionLocal() as db:
        return db.scalar(text("SELECT pg_database_size(current_database())"))


def db_measurement(ids):
    with SessionLocal() as db:
        report_count = db.scalar(select(func.count()).select_from(CloudAgentReport).where(CloudAgentReport.computer_id.in_(ids)))
        diag_count = db.scalar(select(func.count()).select_from(Diagnostic).where(Diagnostic.computer_id.in_(ids)))
        samples = db.scalar(select(func.count()).select_from(ResourceSample).where(ResourceSample.computer_id.in_(ids)))
        states = db.scalar(select(func.count()).select_from(DiagnosticState).where(DiagnosticState.computer_id.in_(ids)))
        buckets = db.scalar(select(func.count()).select_from(ResourceSampleBucket).where(ResourceSampleBucket.computer_id.in_(ids)))
        # pg_column_size(row) captures logical row bytes (not relation/index
        # allocation); whole-database allocated growth is measured separately.
        sizes = {}
        tables = ("diagnostics", "diagnostic_states", "cloud_agent_reports", "resource_samples",
                  "resource_sample_buckets", "monitoring_snapshots")
        existing = set(inspect(db.get_bind()).get_table_names())
        relation_bytes, index_bytes = {}, {}
        for table in tables:
            if table not in existing:
                continue
            sizes[table] = db.scalar(text(f"SELECT coalesce(sum(pg_column_size(t)),0) FROM {table} AS t WHERE computer_id = ANY(:ids)"), {"ids":ids})
            relation_bytes[table] = db.scalar(text("SELECT pg_relation_size(CAST(:name AS regclass))"), {"name":table})
            index_bytes[table] = db.scalar(text("SELECT pg_indexes_size(CAST(:name AS regclass))"), {"name":table})
        return {"diagnostics":diag_count,"diagnostic_states":states,"receipts":report_count,
                "resource_samples":samples,"resource_buckets":buckets,
                "logical_bytes":sum(sizes.values()),"row_bytes_by_table":sizes,
                "relation_bytes_by_table":relation_bytes,"index_bytes_by_table":index_bytes,
                "index_storage_bytes":sum(index_bytes.values())}


def seed(count):
    with SessionLocal.begin() as db:
        lab=Laboratory(lab_code=f"BENCH-{count}",name="Synthetic benchmark",location="Disposable",is_demo=False)
        db.add(lab); db.flush()
        user="benchmark-"+str(count)
        password=secrets.token_urlsafe(24)
        staff=create_cloud_staff(db,user,password,"lab_assistant")
        db.add(StaffLab(staff_id=staff.id,lab_id=lab.id))
        pcs=[Computer(lab_id=lab.id,pc_code=f"BENCH-{i:04d}",is_demo=False) for i in range(count)]
        db.add_all(pcs); db.flush()
        entries=[(pc.id,secrets.token_urlsafe(32)) for pc in pcs]
        db.add_all([AgentCredential(computer_id=pc_id,token_hash=sha256(token.encode()).hexdigest(),
                                    runtime_mode="cloud",is_active=True) for pc_id,token in entries])
        return entries,user,password


def payload(round_index, device_index, software):
    now=(utc_now()-timedelta(minutes=ROUNDS-round_index-1)).isoformat()
    checks=[]
    for name in sorted(DIAGNOSTIC_CHECK_NAMES):
        item={"check_name":name,"check_category":"synthetic","result":"passed","checked_at":now}
        if name in {"cpu_usage","ram_usage","disk_space"}:
            item["measured_value"]=float(20+round_index)
        checks.append(item)
    activity=[{"name":f"Synthetic Application {i:03d}","state":"background","count":1+round_index%2} for i in range(6)]
    telemetry={"software":software,"desktop_state":"available","package_state":"available","activity":activity,
               "activity_state":"available","battery":{"state":"not_applicable"},"inventory_checked_at":now,
               "physical_cores":4,"logical_cores":8,"uptime_seconds":120+round_index*60}
    heartbeat={"operating_system":"Synthetic Linux","extended_monitoring_enabled":True,
               "application_icons_enabled":False,"hostname_reporting_enabled":False}
    return heartbeat,checks,telemetry


async def run_size(count, variant, origin, context, process):
    entries,username,password=seed(count)
    ids=[row[0] for row in entries]
    before_size=db_size()
    semaphore=asyncio.Semaphore(CONCURRENCY)
    timings=[]
    body_bytes=0
    request_count=0
    inventory_acks={}
    replays=[]
    peak_rss=process.memory_info().rss
    cpu_start=sum(process.cpu_times()[:2])
    started=time.perf_counter()
    async with httpx.AsyncClient(base_url=origin,verify=context,trust_env=False,follow_redirects=False,
                                 limits=httpx.Limits(max_connections=CONCURRENCY,max_keepalive_connections=CONCURRENCY),
                                 timeout=60) as client:
        async def request(path,token,body):
            nonlocal body_bytes,request_count,peak_rss
            t=time.perf_counter()
            response=await client.post(path,json=body,headers={"Authorization":"Bearer "+token})
            timings.append((time.perf_counter()-t)*1000)
            request_count+=1
            body_bytes+=len(response.request.content)+len(response.content)
            if request_count%25==0:
                peak_rss=max(peak_rss,process.memory_info().rss)
            if response.status_code!=200:
                raise RuntimeError(f"Unexpected HTTP {response.status_code} for {path}")
            return response.json()
        async def device(round_index,i,token):
            async with semaphore:
                software=[{"name":f"Synthetic Application {j:03d}","category":"desktop","source":"installed","version":"1.0"}
                          for j in range(SOFTWARE_COUNT)]
                if round_index==2 and i%10==0:
                    software[-1]["version"]="2.0"
                heartbeat,checks,telemetry=payload(round_index,i,software)
                report_id=str(uuid4())
                if variant=="baseline":
                    await request("/api/agent/heartbeat",token,heartbeat)
                    body={"report_id":report_id,"diagnostics":checks,"extended_monitoring_enabled":True,"telemetry":telemetry}
                    path="/api/agent/diagnostics"
                else:
                    digest=sha256(json.dumps(software,sort_keys=True,separators=(",",":")).encode()).hexdigest()
                    if inventory_acks.get(i)==digest:
                        telemetry.pop("software")
                    body={"report_id":report_id,"diagnostics":checks,"heartbeat":heartbeat,
                          "telemetry":telemetry,"inventory_digest":digest}
                    path="/api/agent/report"
                result=await request(path,token,body)
                if result["accepted"]!=len(checks):
                    raise RuntimeError("Incorrect accepted diagnostic count")
                if variant in {"optimized", "intelligent"}:
                    inventory_acks[i]=result["inventory_digest"]
                # Actual replay of one acknowledgement per workload.
                if round_index==1 and i==0:
                    retry=await request(path,token,body)
                    if retry["received_at"]!=result["received_at"]:
                        raise RuntimeError("Idempotency acknowledgement changed")
                    replays.append(True)
        for round_index in range(ROUNDS):
            await asyncio.gather(*(device(round_index,i,token) for i,(_,token) in enumerate(entries)))
    ingest_wall=time.perf_counter()-started
    # Same staff-scoped directory load (three requests) after ingestion.
    dashboard=[]
    dashboard_bytes=0
    async with httpx.AsyncClient(base_url=origin,verify=context,trust_env=False,follow_redirects=False,timeout=60) as staff:
        login=await staff.post("/api/staff/session",json={"username":username,"password":password},headers={"Origin":origin})
        if login.status_code!=200:
            raise RuntimeError("Synthetic staff authentication failed")
        for _ in range(3):
            t=time.perf_counter()
            response=await staff.get("/api/monitoring/devices")
            dashboard.append((time.perf_counter()-t)*1000)
            dashboard_bytes+=len(response.content)
            if response.status_code!=200 or response.json()["total"]!=count:
                raise RuntimeError("Incorrect staff directory scope")
    cpu_seconds=sum(process.cpu_times()[:2])-cpu_start
    peak_rss=max(peak_rss,process.memory_info().rss)
    measured=db_measurement(ids)
    if measured["receipts"]!=count*ROUNDS or not replays:
        raise RuntimeError("Diagnostic, receipt or replay invariant failed")
    if variant == "intelligent":
        if measured["diagnostic_states"] != count*len(DIAGNOSTIC_CHECK_NAMES) or measured["diagnostics"] > count*ROUNDS*len(DIAGNOSTIC_CHECK_NAMES):
            raise RuntimeError("Current state or event compression invariant failed")
        if not count <= measured["resource_buckets"] <= count*ROUNDS or measured["resource_samples"]:
            raise RuntimeError("Resource aggregation invariant failed")
    elif measured["diagnostics"] != count*ROUNDS*len(DIAGNOSTIC_CHECK_NAMES):
        raise RuntimeError("Append-only diagnostic baseline invariant failed")
    return {"agents":count,"rounds":ROUNDS,"checks_per_report":len(DIAGNOSTIC_CHECK_NAMES),
            "requests":request_count,"body_bytes":body_bytes,"ingest_p50_ms":round(percentile(timings,.5),2),
            "ingest_p95_ms":round(percentile(timings,.95),2),"ingest_wall_s":round(ingest_wall,2),
            "directory_median_ms":round(percentile(dashboard,.5),2),"directory_body_bytes":dashboard_bytes,
            "physical_database_growth_bytes":db_size()-before_size,
            "api_cpu_s":round(cpu_seconds,2),"api_peak_rss_mib":round(peak_rss/1024**2,2),**measured}


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--variant",choices=("baseline","optimized","intelligent"),required=True)
    parser.add_argument("--api-pid",type=int,required=True)
    parser.add_argument("--ca",required=True)
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    settings=get_settings()
    db=urlsplit(settings.database_url)
    origin=urlsplit(settings.app_public_base_url)
    if not (settings.is_cloud_runtime and settings.cloud_agent_enabled and db.hostname=="127.0.0.1"
            and db.path.startswith("/labnexus_test_bench") and origin.hostname=="127.0.0.1"):
        raise SystemExit("Benchmark requires a dedicated disposable loopback PostgreSQL/HTTPS environment.")
    with SessionLocal() as session:
        if session.scalar(select(func.count()).select_from(Laboratory)):
            raise SystemExit("Benchmark requires an empty disposable database.")
    process=psutil.Process(args.api_pid)
    context=ssl.create_default_context(cafile=args.ca)
    results=[]
    for count in SCALES:
        row=await run_size(count,args.variant,settings.app_public_base_url,context,process)
        results.append(row)
        print(json.dumps(row),flush=True)
        with open(args.output,"w",encoding="utf8") as output:
            json.dump({"variant":args.variant,"concurrency":CONCURRENCY,"software_entries":SOFTWARE_COUNT,"results":results},output,indent=2)


if __name__=="__main__":
    asyncio.run(main())
