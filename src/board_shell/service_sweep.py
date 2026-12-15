"""Sweep a B placement against one *fixed* mesh. No interpolated pass claims."""
import hashlib
from decimal import Decimal
from .module_library import val,vec
from .core import ValidationError
from .curve_fit import _facets
from .service import _evaluate
from .input_guard import read_object


def _steps(low,high,step):
    a=Decimal(str(val(low,"试移起点",-1000,1000)))
    b=Decimal(str(val(high,"试移终点",-1000,1000)))
    d=Decimal(str(val(step,"试移步长",.001,2000)))
    if a>=b:
        raise ValidationError("试移起点必须小于终点。")
    if b-a>d*100:
        raise ValidationError("每次最多计算 101 个位置。请增大步长或缩小范围。")
    nums=[a+i*d for i in range(int((b-a)//d)+1)]
    if nums[-1]!=b:
        nums.append(b)
    return [float(x) for x in nums]


def _original(study):
    path,h=study.proof.reference.files[0]
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=h:
        raise ValidationError("共壳记录已变化，请重新载入。")
    meta=read_object(raw,"共壳记录")
    try:
        x=vec(meta["source_shell"]["window"],4,"原始前窗")
        if x!=meta["limits"]["original"] or x[0]>=x[2] or x[1]>=x[3]:
            return None
    except (TypeError,ValueError,KeyError):
        return None
    offset=study.report["shift_mm"]
    return [x[i]+offset[i%2*2] for i in range(4)]


def _runs(samples,key):
    if all(r[key] is None for r in samples):
        return None
    runs=[]
    previous=False
    for row in samples:
        if row[key]=="clear":
            if not previous:
                runs.append([row["delta"],row["delta"]])
            else:
                runs[-1][1]=row["delta"]
            previous=True
        else:
            previous=False
    return runs


def scan(study,ref,low=-3,high=2,step=.1,*,progress=None,cancelled=None,**options):
    """Scan the B member only. A stays fixed and must be reviewed separately."""
    study.verify()
    mesh=study.mesh
    samples=[]
    deltas=_steps(low,high,step)
    facets=_facets(mesh)
    original=None
    for i,delta in enumerate(deltas):
        if cancelled and cancelled():
            raise ValidationError("本次反查已取消。")
        d=_evaluate(study,facets,ref,only_b=True,**dict(options,move_b=delta))
        r=d["rows"][0]
        if i==0 and r["reference_window_mm"]:
            original=_original(study)
        reserve=r["required_mm"]
        old=None
        if original:
            f=r["window_face_mm"]
            old=min(f[0]-original[0],f[1]-original[1],original[2]-f[2],original[3]-f[3])
        def window(margin):
            return None if margin is None else "clear" if margin>=reserve-1.e-8 else "tight"
        conflict=r["body_conflicts"]
        status=("blocked" if any(h["state"]=="blocked" for h in conflict)
                else "touch" if conflict else "unknown" if r["mounting"] in ("overhang","outside") else "clear")
        peer=("blocked" if any(h["state"]=="blocked" for h in r["peer_hits"])
              else "touch" if r["peer_hits"] else "clear")
        samples.append(dict(delta=delta,hypothesis=bool(delta),datum_mm=r["datum_mm"],
                            static=r["static"],static_margin=r["static_margin_mm"],
                            shell=r["shell"],travel_mm=r["travel_mm"],body=status,
                            conflicts=[h["ref"] for h in conflict],mounting=r["mounting"],
                            peer=peer,peers=[h["ref"] for h in r["peer_hits"]],
                            reference=window(r["fixed_margin_mm"]),reference_margin=r["fixed_margin_mm"],
                            original=window(old),original_margin=old,overall=r["state"]))
        if r.get("board_fit"):
            samples[-1]["board_fit"]=r["board_fit"]
        if progress:
            progress(i+1,len(deltas))
    study.verify()
    kinds=("original","reference","static","shell","body","peer","overall")
    return dict(schema="board-shell/service-sweep-1",ref=ref,axis=d["axes"][0],units="mm",
                source_sha256=mesh["source_sha256"],fixed_mesh=True,
                original_window=original,reference_window=r["reference_window_mm"],
                required_mm=r["required_mm"],static_required_mm=study.report["required_mm"],
                settings={k:v for k,v in d["settings"].items() if k!="move_b"},
                samples=samples,runs={k:_runs(samples,k) for k in kinds})
