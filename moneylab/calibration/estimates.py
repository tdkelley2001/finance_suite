"""High precision estimates. No annual parameter grids or matrix repairs here."""

from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, localcontext
from math import prod

from moneylab.historical._records import CanonicalRecord

from .evidence import Evidence
from .samples import Method, Sample, Specification, resolve


PRECISION = Context(prec=96)
Vector = tuple[Decimal, ...]
Rows = tuple[Vector, ...]


def mean(values):
    return sum(values, Decimal(0)) / len(values) if values else None


def centered(x):
    if not x or min(x) == max(x):
        return (Decimal(0),) * len(x)
    average = mean(x)
    return tuple(v - average for v in x)


def dot(x, y):
    return sum((a*b for a, b in zip(x, y, strict=True)), Decimal(0))


def deviation(x):
    z = centered(x)
    return (dot(z, z) / (len(z)-1)).sqrt() if len(z) > 1 else None


def pearson(x, y):
    a, b = centered(x), centered(y)
    scale = dot(a, a) * dot(b, b)
    return dot(a, b) / scale.sqrt() if scale else None


def years(dates, returns):
    """Nonoverlapping January to December. Input dates are unique and ordered."""
    groups = {}
    for d, rate in zip(dates, returns, strict=True):
        groups.setdefault(d.year, []).append(1 + rate)
    return tuple((year, prod(values)-1) for year, values in groups.items() if len(values) == 12)


@dataclass(frozen=True, slots=True)
class Summary:
    n: int
    average: Decimal | None
    sd: Decimal | None


def summarize(values):
    return Summary(len(values), mean(values), deviation(values))


@dataclass(frozen=True, slots=True)
class Estimate:
    role: str
    simple: Summary
    calendar_years: tuple[int, ...]
    compounded: Summary
    total_losses: tuple[date, ...]
    log: Summary | None
    geometric: Decimal | None
    annual_log_sd: Decimal | None
    expected_simple: Decimal | None


def _estimate(role, days, values):
    losses = tuple(day for day, x in zip(days, values) if x == -1)
    annual = years(days, values)
    changes = None if losses else tuple((1+x).ln() for x in values)
    log = summarize(changes) if changes is not None else None
    growth = volatility = expectation = None
    if log and log.n:
        growth = (12*log.average).exp() - 1
        if log.sd is not None:
            volatility = Decimal(12).sqrt() * log.sd
            expectation = (12*log.average + 6*log.sd**2).exp() - 1
    return Estimate(role, summarize(values), tuple(y for y, _ in annual),
                    summarize(tuple(v for _, v in annual)), losses, log,
                    growth, volatility, expectation), changes


@dataclass(frozen=True, slots=True)
class Matrix:
    roles: tuple[str, ...]
    rows: Rows
    rank: int
    condition_infinity: Decimal | None
    positive_semidefinite: bool


def _norm(rows):
    return max(sum(map(abs, row)) for row in rows)


def _matrix(roles, rows):
    """Numerical symmetric elimination on the Gram matrix, plus inverse for conditioning."""
    n = len(rows)
    a = [list(row) + [Decimal(i == j) for j in range(n)] for i, row in enumerate(rows)]
    rank, valid = 0, True
    threshold = _norm(rows) * Decimal("1e-72") if n else 0
    for j in range(n):
        # Permute both axes to use the largest remaining diagonal. A row or
        # column permutation of the inverse preserves its infinity norm.
        k = max(range(j, n), key=lambda i: a[i][i])
        a[j], a[k] = a[k], a[j]
        for row in a:
            row[j], row[k] = row[k], row[j]
        pivot = a[j][j]
        if pivot <= threshold:
            if pivot < -threshold or any(abs(a[k][j]) > threshold for k in range(j+1, n)):
                valid = False
            continue
        rank += 1
        a[j] = [v/pivot for v in a[j]]
        for i in range(n):
            if i != j:
                a[i] = [x-a[i][j]*y for x, y in zip(a[i], a[j])]
    cond = _norm(rows) * _norm([r[n:] for r in a]) if rank == n and n else None
    return Matrix(roles, rows, rank, cond, valid)


@dataclass(frozen=True, slots=True)
class Dependence:
    observations: int
    degrees_of_freedom: int
    covariance: Matrix | None
    correlation: Matrix | None
    constants: tuple[str, ...]


def _dependence(roles, n, logs):
    if n < 2 or None in logs:
        return Dependence(n, max(0, n-1), None, None, ())
    columns = tuple(map(centered, logs))
    cov = tuple(tuple(dot(x, y)/(n-1) for y in columns) for x in columns)
    active = tuple(i for i in range(len(roles)) if cov[i][i])
    corr = tuple(tuple(Decimal(1) if i == j else cov[i][j] / (cov[i][i]*cov[j][j]).sqrt()
                       for j in active) for i in active)
    return Dependence(n, n-1, _matrix(roles, cov), _matrix(tuple(roles[i] for i in active), corr),
                      tuple(r for i, r in enumerate(roles) if i not in active))


@dataclass(frozen=True, slots=True)
class Result(CanonicalRecord):
    sample: Sample
    marginal: tuple[Estimate, ...]
    common: tuple[Estimate, ...]
    dependence: Dependence
    failures: tuple[str, ...]

    @property
    def selected(self):
        return self.common if self.sample.specification.method is Method.COMMON else self.marginal


def fit(evidence: Evidence, spec: Specification) -> Result:
    sample = resolve(evidence, spec)
    roles = spec.source.roles
    with localcontext(PRECISION):
        marginal, common, logs = [], [], []
        days = sample.common.dates()
        for role, column, coverage in zip(roles, evidence.columns, sample.marginal, strict=True):
            data = dict(column)
            individual = coverage.dates()
            marginal.append(_estimate(role, individual, tuple(data[d] for d in individual))[0])
            joint, changes = _estimate(role, days, tuple(data[d] for d in days))
            common.append(joint)
            logs.append(changes)
        dep = _dependence(roles, len(days), logs)
    problems = list(sample.unavailable)
    selected = common if spec.method is Method.COMMON else marginal
    problems.extend(f"{e.role}/total-loss" for e in selected if e.total_losses)
    if spec.method is not Method.MARGINAL and dep.correlation is not None:
        if dep.degrees_of_freedom < len(dep.correlation.roles):
            problems.append("inadequate-degrees-of-freedom")
        if not (dep.correlation.positive_semidefinite and dep.covariance.positive_semidefinite):
            problems.append("invalid-empirical-matrix")
        if any(e.annual_log_sd and e.role in dep.constants for e in selected):
            problems.append("undefined-joint-correlation")
    return Result(sample, tuple(marginal), tuple(common), dep, tuple(problems))
