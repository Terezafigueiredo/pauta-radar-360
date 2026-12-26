from app.evaluation import binary, summary


def test_summary_known_values():
    s = summary(["a", "a", "b", "b"], ["a", "b", "b", "b"])
    assert s["acuracia"] == 0.75
    assert s["por_classe"]["a"] == {"precisao": 1.0, "recall": 0.5, "f1": 0.667, "suporte": 2}
    assert s["por_classe"]["b"]["precisao"] == 0.667 and s["por_classe"]["b"]["recall"] == 1.0


def test_binary_known_values():
    b = binary([True, True, False, False], [True, False, True, False])
    assert (b["vp"], b["fp"], b["fn"], b["vn"]) == (1, 1, 1, 1)
    assert b["precisao"] == 0.5 and b["recall"] == 0.5 and b["acuracia"] == 0.5


def test_label_row_validation_rejects_empty_and_invalid():
    from app.evaluation import validate_label_row
    ok = {"texto": "x", "tema": "atleta_perfil", "intencao": "duvida", "relevante": "1", "ironia": "0",
          "suspeita_manipulacao": "0", "ambiguo": "0"}
    assert validate_label_row(ok) == []
    assert validate_label_row({**ok, "tema": ""})                     # não rotulado não passa
    assert validate_label_row({**ok, "intencao": "pergunta"})          # fora da taxonomia
    assert validate_label_row({**ok, "relevante": "sim"})              # binário estrito
