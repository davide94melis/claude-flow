"""Le trappole del frontend del demo, dopo `frontend-extract`, e la fase 6 con lo strato frontend (Task 6, piano 04b).

Caratterizzazione: il codice e' dei Task 2-5, qui si fissa che cosa i file della fase 4 portano sul demo reale «dopo la
fase 3». La fixture di modulo `fe_demo` e' la copia di `post_phase3_project` dopo UN solo `frontend-extract`,
condivisa da tutti i test: dopo l'estrazione e' di sola lettura, e il test che scrive (`capabilities-build`) lavora su
una sua copia.
Ogni numero e ogni riga asseriti sono quelli del demo congelato (`examples/.../code/fe/webapp/`), riletti dove serve.
"""
from __future__ import annotations

import csv
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

from phase4_helpers import (
    FE_FILES, FRONTIER, GRAPHML, LAYER_FILES, copy_project, extracted_copy, navigation, report, run_cli, screens,
    text_of, validation,
)
from phase6_helpers import code_line, map_rows
from sdlc_asis.graph import read_layer

JSP = "fe/webapp/"
ORDINE_JS = f"@of-legacy/{JSP}js/ordine.js"

# T-FE-02, 02b, 02c: (pagina di partenza, pagina di arrivo, riga, tipo). Il bersaglio di `ordini` verso
# `ordine-dettaglio` e di `ordine-dettaglio` verso `fatture` porta il parametro (`?id=`, `?idOrdine=`): l'arco e' uno.
# `ordine-dettaglio` verso `ordini` ha DUE occorrenze (L32 `sendRedirect`, L78 un `href`): vale la prima del file.
NAVIGATION_EDGES = [
    ("menu", "ordini", 41, "href"),
    ("menu", "fatture", 49, "href"),
    ("menu", "clienti-admin", 58, "href"),
    ("ordini", "menu", 106, "href"),
    ("ordini", "ordine-dettaglio", 137, "href"),
    ("ordine-dettaglio", "ordini", 32, "redirect"),
    ("ordine-dettaglio", "menu", 78, "href"),
    ("ordine-dettaglio", "fatture", 123, "href"),
    ("fatture", "menu", 91, "href"),
    ("fatture", "ordine-dettaglio", 101, "href"),
    ("clienti-admin", "menu", 101, "href"),
]  # fmt: skip


@pytest.fixture(scope="module")
def fe_demo(post_phase3_project, tmp_path_factory):
    return extracted_copy(post_phase3_project, tmp_path_factory.mktemp("fe_demo"))


def _page(screen_id: str) -> str:
    """`SC:@of-legacy/fe/webapp/ordini.jsp` -> `ordini`."""
    return screen_id.rsplit("/", 1)[1].removesuffix(".jsp")


def _at_line(evidence: str) -> int:
    """`@of-legacy/fe/webapp/menu.jsp#L41` -> 41."""
    return int(evidence.rsplit("#L", 1)[1])


def _form(root: Path, page: str, form: str) -> dict:
    """La voce di `validation-rules.json` del form `form` della pagina `page` (una sola)."""
    found = [e for e in validation(root)["forms"] if e["screen"].endswith(f"/{page}") and e["form"] == form]
    assert len(found) == 1, (page, form, found)
    return found[0]


def _called(entry: dict, name: str) -> dict:
    """La funzione `name` fra quelle che il gestore `entry["handler"]` chiama (una sola)."""
    found = [call for call in entry["handler"]["calls"] if call["name"] == name]
    assert len(found) == 1, (name, [call["name"] for call in entry["handler"]["calls"]])
    return found[0]


def _constants(function: dict) -> dict[str, tuple]:
    """Le costanti di una funzione come `{nome: (valore, percorso, riga)}`."""
    return {c["name"]: (c["value"], c["path"], c["line"]) for c in function["constants"]}


# -- T-FE-02, 02b, 02c: la navigazione ---------------------------------------------------------------------------------


def test_demo_navigation_has_the_trap_path(fe_demo):
    # navigation.json: esattamente gli 11 archi, ognuno con la riga e il tipo del collegamento
    document = navigation(fe_demo)
    actual = sorted((_page(e["src"]), _page(e["dst"]), e["line"], e["kind"]) for e in document["edges"])
    assert actual == sorted(NAVIGATION_EDGES) and len(document["edges"]) == 11
    assert all(edge["src"] != edge["dst"] for edge in document["edges"])  # nessun arco dalla pagina a se' stessa
    assert [_page(s["id"]) for s in document["screens"]] == [
        "clienti-admin", "fatture", "menu", "ordine-dettaglio", "ordini",
    ]
    # la stessa navigazione nello strato del grafo: tipo NAVIGATES, confidence 1.0, evidenza `@repo/percorso#L<riga>`
    _nodes, edges = read_layer(fe_demo / "as-is", "frontend")
    assert sorted((_page(e.src), _page(e.dst), _at_line(e.evidence)) for e in edges) == sorted(
        (src, dst, line) for src, dst, line, _kind in NAVIGATION_EDGES
    )
    assert {(e.rel, e.confidence) for e in edges} == {("NAVIGATES", "1.0")}
    assert all(e.evidence == f"@of-legacy/{JSP}{_page(e.src)}.jsp#L{_at_line(e.evidence)}" for e in edges)
    # e in navigation.graphml
    graphml = ET.fromstring((fe_demo / GRAPHML).read_bytes())
    xml_edges = sorted(
        (
            _page(edge.get("source")), _page(edge.get("target")),
            int(edge.findtext("{*}data[@key='line']")), edge.findtext("{*}data[@key='kind']"),
        )
        for edge in graphml.findall(".//{*}edge")
    )
    assert xml_edges == sorted(NAVIGATION_EDGES)
    # T-FE-02: menu -> ordini -> ordine-dettaglio -> fatture, e il collegamento di menu a clienti-admin (solo ADMIN)
    arcs = {(src, dst) for src, dst, _line, _kind in NAVIGATION_EDGES}
    path = ["menu", "ordini", "ordine-dettaglio", "fatture"]
    assert all(step in arcs for step in zip(path, path[1:]))
    assert ("menu", "fatture") in arcs and ("menu", "clienti-admin") in arcs
    # i collegamenti che le tre trappole indicano stanno davvero alle righe che i file dichiarano
    for src, dst, line, kind in NAVIGATION_EDGES:
        marker = "sendRedirect" if kind == "redirect" else f'href="{dst}.jsp'
        assert marker in code_line(f"{JSP}{src}.jsp", line), (src, dst, line)
    # self_links: una `action` che ricarica la pagina, un `?id=` alla stessa pagina: occorrenza nel report, nessun arco
    links = [(s["id"], link) for s in screens(fe_demo)["screens"] for link in s["links"]]
    assert sum(1 for page, link in links if link["screen"] == page) == report(fe_demo)["self_links"] == 9
    # ogni altro collegamento a una pagina e' un arco, e l'arco ha la riga e il tipo della sua prima occorrenza
    first: dict[tuple[str, str], tuple[int, str]] = {}
    for page, link in links:
        if link["screen"] not in (None, page):
            first.setdefault((_page(page), _page(link["screen"])), (link["line"], link["kind"]))
    assert first == {(src, dst): (line, kind) for src, dst, line, kind in NAVIGATION_EDGES}
    assert report(fe_demo)["external_links"] == 0


# -- T-FE-03: la guardia 403 sta nella pagina --------------------------------------------------------------------------


def test_demo_admin_page_has_a_403_guard_in_the_page(fe_demo):
    by_screen = {s["id"]: s["errors"] for s in screens(fe_demo)["screens"]}
    admin = by_screen[f"SC:@of-legacy/{JSP}clienti-admin.jsp"]
    assert {(e["status"], e["line"], e["condition"]) for e in admin} == {
        (401, 30, "utente == null"),
        (403, 34, '!"ADMIN".equals(ruolo)'),  # il ruolo non e' ADMIN: la risposta e' del JSP, prima di ogni altra cosa
    }
    # nessun'altra pagina risponde 403: solo clienti-admin.jsp e' riservata a un ruolo
    forbidden = sorted(_page(page) for page, errors in by_screen.items() if any(e["status"] == 403 for e in errors))
    assert forbidden == ["clienti-admin"]
    # la riga 34 e' la risposta, e la condizione sta nell'`if` che la contiene (riga 33 del sorgente)
    assert "SC_FORBIDDEN" in code_line(f"{JSP}clienti-admin.jsp", 34)
    assert '!"ADMIN".equals(ruolo)' in code_line(f"{JSP}clienti-admin.jsp", 33)


# -- T-FE-01: i limiti del client --------------------------------------------------------------------------------------


def test_demo_validation_rules_carry_the_client_limits(fe_demo):
    # ordini.jsp, form `nuovoOrdine`: il gestore controllaOrdine chiama quantitaOk, che confronta con MAX_QTA_RIGA
    order = _form(fe_demo, "ordini.jsp", "nuovoOrdine")
    assert order["onsubmit"] == "return controllaOrdine(this)" and order["handler"]["name"] == "controllaOrdine"
    quantity = _called(order, "quantitaOk")
    assert _constants(quantity) == {"MAX_QTA_RIGA": (9999, ORDINE_JS, 6)}
    assert {"line": 17, "text": "qta > MAX_QTA_RIGA"} in quantity["conditions"]
    assert quantity["path"] == ORDINE_JS
    # il gestore ha solo la sua costante: i limiti stanno sotto le funzioni che chiama
    assert _constants(order["handler"]) == {"RIGHE_FORM_ORDINE": (5, ORDINE_JS, 11)}
    # clienti-admin.jsp, form `cliente`: controllaCliente chiama partitaIvaOk, che ammette 11 O 16 caratteri
    customer = _form(fe_demo, "clienti-admin.jsp", "cliente")
    assert customer["onsubmit"] == "return controllaCliente(this)" and customer["handler"]["name"] == "controllaCliente"
    vat = _called(customer, "partitaIvaOk")
    assert _constants(vat) == {
        "LUNGHEZZA_PIVA": (11, ORDINE_JS, 7), "LUNGHEZZA_PIVA_ESTESA": (16, ORDINE_JS, 8),
    }  # fmt: skip
    assert {
        "line": 28, "text": "piva.length == LUNGHEZZA_PIVA || piva.length == LUNGHEZZA_PIVA_ESTESA",
    } in vat["conditions"]
    assert _constants(customer["handler"]) == {}
    # le righe citate sono quelle delle dichiarazioni nel sorgente
    for name, value, line in (("MAX_QTA_RIGA", 9999, 6), ("LUNGHEZZA_PIVA", 11, 7), ("LUNGHEZZA_PIVA_ESTESA", 16, 8)):
        assert code_line(f"{JSP}js/ordine.js", line).strip() == f"var {name} = {value};"
    # i soli numeri che i gestori raggiungono: il limite della quantita' e le due lunghezze della partita IVA
    limits = {
        (entry["screen"].rsplit("/", 1)[1], call["name"], name, value)
        for entry in validation(fe_demo)["forms"]
        for call in entry["handler"]["calls"]
        for name, (value, _path, _line) in _constants(call).items()
        if isinstance(value, int)
    }
    assert limits == {
        ("ordini.jsp", "quantitaOk", "MAX_QTA_RIGA", 9999),
        ("clienti-admin.jsp", "partitaIvaOk", "LUNGHEZZA_PIVA", 11),
        ("clienti-admin.jsp", "partitaIvaOk", "LUNGHEZZA_PIVA_ESTESA", 16),
    }


# -- i conti e la frontiera --------------------------------------------------------------------------------------------


def test_demo_report_counts(fe_demo):
    done = report(fe_demo)
    assert {key: done[key] for key in (
        "screens", "functions", "navigates", "consumes", "edges", "unresolved_calls", "unresolved_handlers",
        "self_links", "external_links",
    )} == {
        "screens": 5, "functions": 27, "navigates": 11, "consumes": 0, "edges": 11, "unresolved_calls": 0,
        "unresolved_handlers": 0, "self_links": 9, "external_links": 0,
    }  # fmt: skip
    assert done["files"] == {"javascript": 2, "jsp": 5}
    assert done["partial_parse"] == {} and done["language_inventory_only"] == {}
    # i conti del report sono quelli dello strato e dei file di as-is/fe/
    nodes, edges = read_layer(fe_demo / "as-is", "frontend")
    kinds = [sum(1 for node in nodes if node.kind == kind) for kind in ("screen", "method")]
    assert kinds == [done["screens"], done["functions"]]
    assert len(edges) == done["edges"] == done["navigates"] + done["consumes"]
    assert len(screens(fe_demo)["screens"]) == len(navigation(fe_demo)["screens"]) == done["screens"]
    assert len(navigation(fe_demo)["edges"]) == done["navigates"]
    # ogni form con un gestore `onsubmit` ha trovato la sua funzione: sei voci in validation-rules.json
    assert len(validation(fe_demo)["forms"]) == 6


def test_demo_frontier_has_only_the_header(fe_demo):
    assert (fe_demo / FRONTIER).read_bytes() == b"node,reason,evidence\n"
    # e' vuota perche' non c'e' nulla da dire: le tre ragioni che la riempiono valgono zero nel report
    done = report(fe_demo)
    assert done["unresolved_calls"] == 0 and done["partial_parse"] == {} and done["language_inventory_only"] == {}
    assert done["consumes"] == 0  # nessuna chiamata HTTP del client: ne' archi CONSUMES ne' chiamate senza endpoint


# -- la fase 6 con lo strato frontend ----------------------------------------------------------------------------------


def test_capabilities_build_after_the_extract(fe_demo, tmp_path):
    root = copy_project(fe_demo, tmp_path / "caps")
    before = {rel: (root / rel).read_bytes() for rel in (*LAYER_FILES, *FE_FILES)}
    done = run_cli("capabilities-build", root)
    out, err = done.stdout.decode("utf-8"), done.stderr.decode("utf-8")
    assert done.returncode == 0, out + err
    assert "Traceback" not in err
    assert out.splitlines()[-1].startswith("capabilities: ")
    # lo strato frontend c'e': mancano solo i due che nessuna fase ha ancora scritto (db e integrations)
    warnings = [line for line in err.splitlines() if line.startswith("warning:")]
    assert warnings == [
        f"warning: the {layer} layer of the graph is missing: its nodes and edges are not part of the capabilities"
        for layer in ("db", "integrations")
    ]
    assert "frontend" not in err
    document = yaml.safe_load(text_of(root / "as-is/capabilities.yaml"))
    assert document["layers"] == ["scan", "backend", "frontend"]
    assert document["missing_layers"] == ["db", "integrations"]
    # la fase 6 non riscrive lo strato frontend ne' i file di as-is/fe/, e il grafo unito li porta ancora
    assert {rel: (root / rel).read_bytes() for rel in before} == before
    with (root / "as-is/graph/nodes.csv").open(encoding="utf-8", newline="") as handle:
        node_ids = [row["id"] for row in csv.DictReader(handle)]
    with (root / "as-is/graph/edges.csv").open(encoding="utf-8", newline="") as handle:
        edge_rels = [row["rel"] for row in csv.DictReader(handle)]
    assert sum(1 for n in node_ids if n.startswith("SC:@of-legacy/")) == 5
    assert sum(1 for n in node_ids if n.startswith("M:@of-legacy/fe/")) == 27
    assert edge_rels.count("NAVIGATES") == 11
    # i sette file del frontend sono tutti membri di una capability di livello 3 e nessuno resta senza posto.
    # menu.jsp non importa nulla di Java: senza gli archi NAVIGATES non avrebbe vicini, e resterebbe non assegnato.
    frontend_files = {f"F:@of-legacy/{JSP}{name}" for name in (
        "clienti-admin.jsp", "fatture.jsp", "menu.jsp", "ordine-dettaglio.jsp", "ordini.jsp", "js/comune.js",
        "js/ordine.js",
    )}  # fmt: skip
    members = {row["member"] for row in map_rows(root) if row["level"] == "3"}
    assert frontend_files <= members
    assert not frontend_files & set(document["unassigned_units"])
    # e il progetto passa `validate`
    checked = run_cli("validate", root)
    assert checked.returncode == 0, checked.stdout.decode("utf-8") + checked.stderr.decode("utf-8")
    assert "OK" in checked.stdout.decode("utf-8")
