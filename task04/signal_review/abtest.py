"""A/B-тесты подходов для менеджеров-людей и ИИ-менеджеров.

Люди: делим по операторам или сменам, сравниваем долю успешных исходов z-тестом.
ИИ-менеджеры: вариант можно выбирать в каждом звонке, поэтому добавлено сэмплирование Томпсона
(бандит постепенно отдаёт больше трафика выигрывающему варианту).
"""
import math
import random
from statistics import NormalDist

N = NormalDist()


def z_test(conv_a: int, n_a: int, conv_b: int, n_b: int) -> dict:
    pa, pb = conv_a / n_a, conv_b / n_b
    pooled = (conv_a + conv_b) / (n_a + n_b)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n_a + 1 / n_b))
    z = (pb - pa) / se if se else 0.0
    p = 2 * (1 - N.cdf(abs(z)))
    return {"pA": pa, "pB": pb, "diff": pb - pa, "z": z, "p": p}


def sample_size(p1: float, p2: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Сколько наблюдений нужно на каждый вариант, чтобы заметить разницу p1 → p2."""
    za, zb = N.inv_cdf(1 - alpha / 2), N.inv_cdf(power)
    pbar = (p1 + p2) / 2
    n = (za * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 / (p1 - p2) ** 2
    return math.ceil(n)


def thompson_shares(arms: list[tuple[int, int]], draws: int = 4000, seed: int = 7) -> list[float]:
    """Вероятность, что вариант лучший (доля трафика, которую ему отдаст бандит)."""
    rnd = random.Random(seed)
    wins = [0] * len(arms)
    for _ in range(draws):
        samples = [rnd.betavariate(1 + c, 1 + n - c) for c, n in arms]
        wins[samples.index(max(samples))] += 1
    return [w / draws for w in wins]


def summarize(exp: dict, alpha: float = 0.05) -> dict:
    variants = []
    for variant in exp["variants"]:
        if "byManager" in variant:
            rows = variant["byManager"].values()
            variant = {**variant, "success": sum(r["success"] for r in rows), "n": sum(r["n"] for r in rows)}
        variants.append(variant)
    a, b = variants
    t = z_test(a["success"], a["n"], b["success"], b["n"])
    target = exp.get("minDetectable", 0.08)
    need = sample_size(t["pA"], min(0.99, t["pA"] + target), alpha)
    if min(a["n"], b["n"]) < need:
        status = "мало данных"
    elif t["p"] < alpha:
        status = "есть победитель: " + (b["name"] if t["diff"] > 0 else a["name"])
    else:
        status = "разницы не видно"
    out = {**exp, "variants": variants, "test": t, "needPerArm": need, "status": status}
    if exp.get("audience") == "ИИ-менеджер":
        out["banditShares"] = thompson_shares([(a["success"], a["n"]), (b["success"], b["n"])])
    return out
