"""Métricas de avaliação (acurácia, precisão, recall, F1) contra rótulos humanos."""
from __future__ import annotations


def per_class(y_true: list[str], y_pred: list[str]) -> dict[str, dict[str, float]]:
    labels = sorted(set(y_true) | set(y_pred))
    out: dict[str, dict[str, float]] = {}
    for lab in labels:
        tp = sum(t == lab and p == lab for t, p in zip(y_true, y_pred))
        fp = sum(t != lab and p == lab for t, p in zip(y_true, y_pred))
        fn = sum(t == lab and p != lab for t, p in zip(y_true, y_pred))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        out[lab] = {"precisao": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3),
                    "suporte": sum(t == lab for t in y_true)}
    return out


def summary(y_true: list[str], y_pred: list[str]) -> dict:
    """Acurácia + médias macro (somente sobre classes presentes nos rótulos verdadeiros)."""
    if not y_true:
        return {"n": 0}
    pc = per_class(y_true, y_pred)
    present = [lab for lab in pc if pc[lab]["suporte"] > 0]
    macro = {m: round(sum(pc[lab][m] for lab in present) / len(present), 3) for m in ("precisao", "recall", "f1")}
    acc = sum(t == p for t, p in zip(y_true, y_pred)) / len(y_true)
    return {"n": len(y_true), "acuracia": round(acc, 3), "macro": macro, "por_classe": pc}


def binary(y_true: list[bool], y_pred: list[bool]) -> dict:
    tp = sum(t and p for t, p in zip(y_true, y_pred))
    fp = sum((not t) and p for t, p in zip(y_true, y_pred))
    fn = sum(t and (not p) for t, p in zip(y_true, y_pred))
    tn = sum((not t) and (not p) for t, p in zip(y_true, y_pred))
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"n": len(y_true), "acuracia": round((tp + tn) / len(y_true), 3) if y_true else 0.0,
            "precisao": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3),
            "vp": tp, "fp": fp, "fn": fn, "vn": tn}


# ------------------------------------------------------------------ rotulagem humana (ampliação da amostra)
LABEL_FIELDS = ("tema", "intencao", "relevante", "ironia", "suspeita_manipulacao", "ambiguo")


def validate_label_row(row: dict) -> list[str]:
    """Erros de um rótulo HUMANO preenchido (vazio = ainda não rotulado). Não completa nada sozinho."""
    from app.schemas import Intencao, Tema

    errs = []
    if not (row.get("texto") or "").strip():
        errs.append("texto vazio")
    if row.get("tema") not in {t.value for t in Tema}:
        errs.append(f"tema inválido ou vazio: {row.get('tema')!r}")
    if row.get("intencao") not in {i.value for i in Intencao}:
        errs.append(f"intenção inválida ou vazia: {row.get('intencao')!r}")
    for f in ("relevante", "ironia", "suspeita_manipulacao", "ambiguo"):
        if row.get(f) not in {"0", "1"}:
            errs.append(f"{f} deve ser 0 ou 1: {row.get(f)!r}")
    return errs
