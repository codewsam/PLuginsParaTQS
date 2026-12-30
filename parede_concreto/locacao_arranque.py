# -*- coding: utf-8 -*-
"""
================================================================================
G3 PLUGINS - PAREDE DE CONCRETO: LOCACAO DE ARRANQUE
================================================================================
Distribui automaticamente bolinhas de arranque ao longo do eixo central de
todas as PAREDES DE CONCRETO do desenho (Nivel 240 sem hachura de alvenaria
do Nivel 246):
  - Trechos retos: bolinhas no Nivel 244 (Cor: Por nivel, Estilo: -1, r=2.5 cm)
  - Interseccoes (L, T, +): bolinhas no Nivel 245 (Cor: Por nivel, Estilo: -1, r=2.5 cm)

Fluxo:
  1. Abre dialogo limpo (em processo pythonw isolado) perguntando o espacamento (cm).
  2. Permite marcar os vaos de porta usando janela retangular nativa do TQS
     (rubberband GetSecondPoint). Ao pressionar <Esc>, <Enter> ou Botao Direito,
     executa imediatamente.
  3. Integrado ao Desfazer universal (g3_undo).
================================================================================
"""
import os
import sys
import json
import math
import shutil
import ctypes
import traceback
import subprocess

try:
    from TQS import TQSDwg, TQSEag, TQSUtil
except Exception:
    TQSDwg = None
    TQSEag = None
    TQSUtil = None

NIVEL_PAREDE = 240
NIVEL_VAO_255 = 255
NIVEL_ALVENARIA = 246
NIVEL_HACHURA_EXCLUIR = 249
NIVEL_ARRANQUE = 244
NIVEL_INTERSECCAO = 245
COR_POR_NIVEL = -1       # Por nivel
ESTILO_POR_NIVEL = -1    # -1: Por nivel
RAIO_ARRANQUE = 2.5

ESPESSURA_MIN_CM = 6.0
ESPESSURA_MAX_CM = 40.0


# ==============================================================================
# INTERFACE G3 COM PRE-VISUALIZACAO CAD INTERATIVA (PROCESSO ISOLADO)
# ==============================================================================
def _localizar_pythonw():
    candidatos = []
    for base in (getattr(sys, "base_prefix", ""), getattr(sys, "exec_prefix", ""), sys.prefix):
        if base:
            candidatos.append(os.path.join(base, "pythonw.exe"))
            candidatos.append(os.path.join(base, "python.exe"))
    if sys.executable and "python" in os.path.basename(sys.executable).lower():
        dir_exe = os.path.dirname(sys.executable)
        candidatos.append(os.path.join(dir_exe, "pythonw.exe"))
        candidatos.append(sys.executable)
    for nome in ("pythonw", "python"):
        w = shutil.which(nome)
        if w and "WindowsApps" not in w:
            candidatos.append(w)
    for c in candidatos:
        if c and os.path.exists(c):
            return c
    return None


def _calcular_arranques_puro(
    dados_dwg,
    espacamento,
    ids_255_ativos=None,
    zonas_proibidas=None,
    pontos_excluidos=None,
    tipos_trocados=None,
):
    """
    Calcula (pontos_244, pontos_245, bloqueados) em Python puro a partir dos
    poligonos extraidos do DWG, aplicando vãos N255 ativados, zonas retangulares
    proibidas, bolinhas desmarcadas individualmente e trocas de tipo (N244 <-> N245).
    """
    paredes_240 = dados_dwg.get("paredes_240") or []
    poligonos_255 = dados_dwg.get("poligonos_255") or []
    existentes = dados_dwg.get("existentes") or []
    ids_255 = set(ids_255_ativos or [])
    zonas = zonas_proibidas or []
    excluidos = pontos_excluidos or []
    trocados = tipos_trocados or []

    paredes_ativas = list(paredes_240)
    for idx in sorted(ids_255):
        if 0 <= idx < len(poligonos_255):
            paredes_ativas.append(poligonos_255[idx])

    if not paredes_ativas:
        return [], [], []

    segs_240 = []
    for poly in paredes_240:
        segs_240.extend(extrair_eixos_parede(poly))

    segs_255_aux = []
    for poly in poligonos_255:
        segs_255_aux.extend(extrair_eixos_parede(poly))

    interseccoes = detectar_interseccoes(
        segs_240, segmentos_255_aux=segs_255_aux, poligonos_240=paredes_240
    )

    todos_segmentos = []
    for poly in paredes_ativas:
        todos_segmentos.extend(extrair_eixos_parede(poly))
    todos_segmentos = _mesclar_segmentos_colineares(todos_segmentos)

    pts_244_raw, pts_245_raw = gerar_pontos_arranque(
        todos_segmentos, espacamento, existentes=existentes, interseccoes_pre=interseccoes
    )

    def _esta_proibido(px, py):
        for rx0, ry0, rx1, ry1 in zonas:
            if rx0 <= px <= rx1 and ry0 <= py <= ry1:
                return True
        for ex, ey in excluidos:
            if abs(px - ex) <= 4.0 and abs(py - ey) <= 4.0:
                if math.hypot(px - ex, py - ey) <= 4.0:
                    return True
        return False

    def _nivel_efetivo(px, py, nivel_padrao):
        nivel = nivel_padrao
        for tx, ty, nv_dest in trocados:
            if abs(px - tx) <= 4.0 and abs(py - ty) <= 4.0:
                if math.hypot(px - tx, py - ty) <= 4.0:
                    nivel = int(nv_dest)
        return nivel

    pontos_244 = []
    pontos_245 = []
    bloqueados = []

    for px, py in pts_244_raw:
        nv = _nivel_efetivo(px, py, NIVEL_ARRANQUE)
        if _esta_proibido(px, py):
            bloqueados.append((px, py, nv))
        elif nv == NIVEL_INTERSECCAO:
            pontos_245.append((px, py))
        else:
            pontos_244.append((px, py))

    for px, py in pts_245_raw:
        nv = _nivel_efetivo(px, py, NIVEL_INTERSECCAO)
        if _esta_proibido(px, py):
            bloqueados.append((px, py, nv))
        elif nv == NIVEL_ARRANQUE:
            pontos_244.append((px, py))
        else:
            pontos_245.append((px, py))

    return pontos_244, pontos_245, bloqueados


def _executar_dialogo_preview_tk(dados_dwg, valor_padrao=30.0):
    """
    Janela G3 com pre-visualizacao CAD 2D interativa para Locacao de Arranque:
      - Permite ajustar o espacamento em tempo real (presets 15 / 20 / 25 / 30 cm).
      - Modo 'Proibir Arranque': clique numa bolinha, clique num vao N255 ativo ou
        arraste um retangulo sobre qualquer regiao onde NAO pode ter arranque.
      - Modo 'Incluir Janela (N255)': clique ou arraste retangulo sobre vaos N255
        onde PODE ter arranque (ex: sob janelas).
      - Modo 'Navegar' (ou botao direito/meio em qualquer modo): mover planta.
      - Scroll: zoom centrado no cursor | Ctrl+Z: desfazer ultima marcacao.
    """
    import tkinter as tk

    resultado = {"dados": None}

    # Paleta oficial G3 (Azul Claro & Branco)
    C_BG_TOP = "#e6f2ff"
    C_WHITE = "#ffffff"
    C_CARD = "#f8fbff"
    C_CARD_HOVER = "#eef6ff"
    C_BORDER = "#cfe4fc"
    C_ACCENT = "#2563eb"
    C_ACCENT_DARK = "#1d4ed8"
    C_DANGER = "#dc2626"
    C_DANGER_BG = "#fef2f2"
    C_OK = "#16a34a"
    C_WARN = "#d97706"
    C_TEXT = "#0f172a"
    C_MUTED = "#475569"
    C_SUBTLE = "#64748b"
    C_CANVAS_BG = "#0b1220"

    root = tk.Tk()
    root.title("G3 Engenharia — Locação de Arranque")
    root.configure(bg=C_WHITE)
    root.resizable(True, True)
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    larg_w = min(1240, max(980, sw - 60))
    alt_w = min(800, max(660, sh - 80))
    root.geometry("%dx%d+%d+%d" % (larg_w, alt_w, max(10, (sw - larg_w) // 2), max(10, (sh - alt_w) // 2)))
    root.minsize(940, 620)

    paredes_240 = dados_dwg.get("paredes_240") or []
    poligonos_255 = dados_dwg.get("poligonos_255") or []
    alvenarias = dados_dwg.get("alvenarias") or []
    existentes = dados_dwg.get("existentes") or []
    bbs_255 = [_bbox_poligono(p) for p in poligonos_255]

    estado = {
        "espacamento": float(valor_padrao),
        "modo": "proibir",       # "proibir" | "incluir_255" | "trocar_tipo"
        "ids_255": set(),        # indices em poligonos_255 ativados
        "zonas_proibidas": [],   # lista de (x0, y0, x1, y1)
        "pontos_excluidos": [],  # lista de (x, y) desmarcados individualmente
        "tipos_trocados": [],    # lista de (x, y, nivel_destino: 244 | 245)
        "historico": [],         # pilha para Ctrl+Z
        "pts_244": [],
        "pts_245": [],
        "bloqueados": [],
        # Camera CAD
        "scale": 1.0,
        "ox": 0.0,
        "oy": 0.0,
        "bbox": (0.0, 0.0, 100.0, 100.0),
        "pan_drag": None,
        "sel_rect": None,        # (sx0, sy0, sx1, sy1)
        "needs_fit": True,
        "after_id": None,
    }

    # Calcula bounding box global da planta
    all_xs, all_ys = [], []
    for grp in (paredes_240, poligonos_255, alvenarias):
        for poly in grp:
            for px, py in poly:
                all_xs.append(px)
                all_ys.append(py)
    for ex, ey in existentes:
        all_xs.append(ex)
        all_ys.append(ey)
    if all_xs and all_ys:
        estado["bbox"] = (min(all_xs), min(all_ys), max(all_xs), max(all_ys))

    var_esp = tk.StringVar(master=root, value=("%g" % valor_padrao))

    # ------------------------------------------------------------------
    # TOPBAR G3
    # ------------------------------------------------------------------
    topbar = tk.Frame(root, bg=C_BG_TOP, height=56)
    topbar.pack(fill="x", side="top")
    topbar.pack_propagate(False)
    tk.Frame(root, bg=C_BORDER, height=1).pack(fill="x", side="top")

    tb_in = tk.Frame(topbar, bg=C_BG_TOP)
    tb_in.pack(fill="both", expand=True, padx=16, pady=8)

    logo_box = tk.Frame(
        tb_in, bg=C_WHITE, width=36, height=36,
        highlightthickness=1, highlightbackground=C_BORDER,
    )
    logo_box.pack(side="left", padx=(0, 11))
    logo_box.pack_propagate(False)
    _logo_ref = None
    try:
        lp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo_g3.png")
        if os.path.exists(lp):
            raw = tk.PhotoImage(file=lp)
            fat = max(1, int(max(raw.width(), raw.height()) / 28))
            _logo_ref = raw.subsample(fat, fat) if fat > 1 else raw
            tk.Label(logo_box, image=_logo_ref, bg=C_WHITE).pack(expand=True)
        else:
            tk.Label(logo_box, text="G3", bg=C_WHITE, fg=C_ACCENT, font=("Segoe UI", 10, "bold")).pack(expand=True)
    except Exception:
        tk.Label(logo_box, text="G3", bg=C_WHITE, fg=C_ACCENT, font=("Segoe UI", 10, "bold")).pack(expand=True)

    tb_txt = tk.Frame(tb_in, bg=C_BG_TOP)
    tb_txt.pack(side="left", fill="y")
    tk.Label(
        tb_txt, text="Locação de Arranque", bg=C_BG_TOP, fg=C_TEXT,
        font=("Segoe UI", 12, "bold"), anchor="w",
    ).pack(anchor="w")
    tk.Label(
        tb_txt, text="Paredes de Concreto  •  Pré-visualização Interativa",
        bg=C_BG_TOP, fg=C_ACCENT, font=("Segoe UI", 8, "bold"), anchor="w",
    ).pack(anchor="w")

    # ------------------------------------------------------------------
    # RODAPE G3
    # ------------------------------------------------------------------
    footer = tk.Frame(root, bg=C_BG_TOP, height=52)
    footer.pack(fill="x", side="bottom")
    footer.pack_propagate(False)
    tk.Frame(root, bg=C_BORDER, height=1).pack(fill="x", side="bottom")

    ft_in = tk.Frame(footer, bg=C_BG_TOP)
    ft_in.pack(fill="both", expand=True, padx=16, pady=9)

    lbl_rodape = tk.Label(
        ft_in, text="", bg=C_BG_TOP, fg=C_MUTED, font=("Segoe UI", 9, "bold"), anchor="w"
    )
    lbl_rodape.pack(side="left")

    def _cancelar(_ev=None):
        resultado["dados"] = None
        root.destroy()

    def _confirmar(_ev=None):
        resultado["dados"] = {
            "espacamento": estado["espacamento"],
            "pontos_244": [[round(px, 4), round(py, 4)] for px, py in estado["pts_244"]],
            "pontos_245": [[round(px, 4), round(py, 4)] for px, py in estado["pts_245"]],
            "qtd_paredes": len(paredes_240) + len(estado["ids_255"]),
            "qtd_255_sel": len(estado["ids_255"]),
            "qtd_bloqueados": len(estado["bloqueados"]),
        }
        root.destroy()

    btn_gerar = tk.Button(
        ft_in, text="Gerar Arranques no TQS", command=_confirmar,
        bg=C_ACCENT, fg=C_WHITE, activebackground=C_ACCENT_DARK, activeforeground=C_WHITE,
        relief="flat", bd=0, padx=18, pady=6, cursor="hand2",
        font=("Segoe UI", 9, "bold"),
    )
    btn_gerar.pack(side="right", padx=(8, 0))

    btn_cancel = tk.Button(
        ft_in, text="Cancelar", command=_cancelar,
        bg=C_WHITE, fg=C_MUTED, activebackground=C_CARD_HOVER, activeforeground=C_TEXT,
        relief="flat", bd=0, padx=14, pady=6, cursor="hand2",
        highlightthickness=1, highlightbackground=C_BORDER,
        font=("Segoe UI", 9, "bold"),
    )
    btn_cancel.pack(side="right")

    # ------------------------------------------------------------------
    # CORPO PRINCIPAL: CONTROLES A ESQUERDA + PREVIEW CAD A DIREITA
    # ------------------------------------------------------------------
    main = tk.Frame(root, bg=C_WHITE)
    main.pack(fill="both", expand=True, padx=14, pady=12)

    left = tk.Frame(main, bg=C_WHITE, width=290)
    left.pack(side="left", fill="y", padx=(0, 12))
    left.pack_propagate(False)

    def _criar_card(titulo):
        card = tk.Frame(
            left, bg=C_CARD, padx=12, pady=10,
            highlightthickness=1, highlightbackground=C_BORDER,
        )
        card.pack(fill="x", pady=(0, 10))
        tk.Label(
            card, text=titulo.upper(), bg=C_CARD, fg=C_ACCENT,
            font=("Segoe UI", 8, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Frame(card, bg="#e2effe", height=1).pack(fill="x", pady=(4, 8))
        return card

    # --- CARD 1: ESPACAMENTO ---
    c_esp = _criar_card("Espaçamento")
    row_esp = tk.Frame(c_esp, bg=C_CARD)
    row_esp.pack(fill="x")
    tk.Label(row_esp, text="Entre arranques (cm):", bg=C_CARD, fg=C_TEXT, font=("Segoe UI", 9)).pack(side="left")
    ent_esp = tk.Entry(
        row_esp, textvariable=var_esp, width=8, justify="center",
        bg=C_WHITE, fg=C_TEXT, font=("Segoe UI", 10, "bold"),
        relief="flat", highlightthickness=1, highlightbackground=C_BORDER, highlightcolor=C_ACCENT,
    )
    ent_esp.pack(side="right", ipady=2)

    row_presets = tk.Frame(c_esp, bg=C_CARD)
    row_presets.pack(fill="x", pady=(8, 0))
    for v_pre in (15, 20, 25, 30):
        tk.Button(
            row_presets, text=f"{v_pre} cm",
            command=lambda vp=v_pre: var_esp.set(str(vp)),
            bg=C_WHITE, fg=C_ACCENT, activebackground=C_CARD_HOVER, activeforeground=C_ACCENT_DARK,
            relief="flat", bd=0, padx=9, pady=3, cursor="hand2",
            highlightthickness=1, highlightbackground=C_BORDER,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", expand=True, fill="x", padx=2)

    # --- CARD 2: FERRAMENTAS DE SELECAO NO PREVIEW ---
    c_ferr = _criar_card("Marcar no Preview")
    _modo_btns = {}

    def _salvar_undo():
        estado["historico"].append((
            set(estado["ids_255"]),
            list(estado["zonas_proibidas"]),
            list(estado["pontos_excluidos"]),
            list(estado["tipos_trocados"]),
        ))
        if len(estado["historico"]) > 40:
            estado["historico"].pop(0)
        _atualizar_botoes_acao()

    def _desfazer(_ev=None):
        if not estado["historico"]:
            return
        ids_old, zonas_old, excl_old, tipos_old = estado["historico"].pop()
        estado["ids_255"] = ids_old
        estado["zonas_proibidas"] = zonas_old
        estado["pontos_excluidos"] = excl_old
        estado["tipos_trocados"] = tipos_old
        _recalcular_e_desenhar()

    def _limpar_bloqueios():
        if not estado["zonas_proibidas"] and not estado["pontos_excluidos"]:
            return
        _salvar_undo()
        estado["zonas_proibidas"] = []
        estado["pontos_excluidos"] = []
        _recalcular_e_desenhar()

    def _set_modo(m):
        estado["modo"] = m
        for chave, b in _modo_btns.items():
            ativo = (chave == m)
            if chave == "proibir":
                b.configure(
                    bg=C_DANGER if ativo else C_WHITE,
                    fg=C_WHITE if ativo else C_DANGER,
                    highlightbackground=C_DANGER if ativo else "#fca5a5",
                )
            elif chave == "incluir_255":
                b.configure(
                    bg=C_OK if ativo else C_WHITE,
                    fg=C_WHITE if ativo else C_OK,
                    highlightbackground=C_OK if ativo else "#86efac",
                )
            elif chave == "trocar_tipo":
                b.configure(
                    bg=C_WARN if ativo else C_WHITE,
                    fg=C_WHITE if ativo else C_WARN,
                    highlightbackground=C_WARN if ativo else "#fcd34d",
                )
        canvas.configure(cursor="crosshair")
        if m == "proibir":
            lbl_modo_info.configure(
                text="Arraste um retângulo ou clique em bolinhas/paredes onde NÃO pode ter arranque. Botão direito em uma zona vermelha remove."
            )
        elif m == "incluir_255":
            lbl_modo_info.configure(
                text="Clique ou arraste retângulo sobre vãos/janelas para incluir ou remover arranques neles."
            )
        else:
            lbl_modo_info.configure(
                text="Clique em uma bolinha ou arraste um retângulo sobre várias para alternar entre trecho (ciano) e intersecção (amarelo)."
            )

    for chave, rotulo in [
        ("proibir", "Proibir Arranque (Bloquear)"),
        ("incluir_255", "Incluir Vão / Janela"),
        ("trocar_tipo", "Trocar Tipo da Bolinha"),
    ]:
        b = tk.Button(
            c_ferr, text=rotulo, command=lambda c=chave: _set_modo(c),
            relief="flat", bd=0, padx=10, pady=6, cursor="hand2",
            highlightthickness=1, font=("Segoe UI", 8, "bold"), anchor="w",
        )
        b.pack(fill="x", pady=3)
        _modo_btns[chave] = b

    lbl_modo_info = tk.Label(
        c_ferr, text="", bg=C_CARD, fg=C_MUTED,
        font=("Segoe UI", 8), justify="left", wraplength=255, anchor="w",
    )
    lbl_modo_info.pack(fill="x", pady=(6, 0))

    row_act = tk.Frame(c_ferr, bg=C_CARD)
    row_act.pack(fill="x", pady=(8, 0))
    btn_undo = tk.Button(
        row_act, text="Desfazer (Ctrl+Z)", command=_desfazer,
        bg=C_WHITE, fg=C_MUTED, activebackground=C_CARD_HOVER, activeforeground=C_TEXT,
        relief="flat", bd=0, padx=8, pady=4, cursor="hand2",
        highlightthickness=1, highlightbackground=C_BORDER,
        font=("Segoe UI", 8, "bold"),
    )
    btn_undo.pack(side="left", expand=True, fill="x", padx=(0, 4))

    btn_limpar = tk.Button(
        row_act, text="Limpar Bloqueios", command=_limpar_bloqueios,
        bg=C_WHITE, fg=C_DANGER, activebackground=C_DANGER_BG, activeforeground=C_DANGER,
        relief="flat", bd=0, padx=8, pady=4, cursor="hand2",
        highlightthickness=1, highlightbackground="#fca5a5",
        font=("Segoe UI", 8, "bold"),
    )
    btn_limpar.pack(side="left", expand=True, fill="x", padx=(4, 0))

    # ------------------------------------------------------------------
    # DIREITA: CANVAS CAD INTERATIVO
    # ------------------------------------------------------------------
    right = tk.Frame(main, bg=C_CARD, highlightthickness=1, highlightbackground=C_BORDER)
    right.pack(side="right", fill="both", expand=True)

    pv_bar = tk.Frame(right, bg=C_BG_TOP, height=40)
    pv_bar.pack(fill="x", side="top")
    pv_bar.pack_propagate(False)
    tk.Frame(right, bg=C_BORDER, height=1).pack(fill="x", side="top")

    pv_in = tk.Frame(pv_bar, bg=C_BG_TOP)
    pv_in.pack(fill="both", expand=True, padx=10, pady=6)

    tk.Label(
        pv_in, text="PRÉ-VISUALIZAÇÃO DA PLANTA", bg=C_BG_TOP, fg=C_ACCENT,
        font=("Segoe UI", 8, "bold"),
    ).pack(side="left")

    btn_fit = tk.Button(
        pv_in, text="Enquadrar", command=lambda: _fit_view(),
        bg=C_WHITE, fg=C_MUTED, activebackground=C_CARD_HOVER, activeforeground=C_TEXT,
        relief="flat", bd=0, padx=10, pady=2, cursor="hand2",
        highlightthickness=1, highlightbackground=C_BORDER,
        font=("Segoe UI", 8, "bold"),
    )
    btn_fit.pack(side="right")

    tk.Label(
        pv_in, text="Scroll: zoom  •  Botão direito: mover planta",
        bg=C_BG_TOP, fg=C_SUBTLE, font=("Segoe UI", 8),
    ).pack(side="right", padx=(0, 10))

    canvas = tk.Canvas(right, bg=C_CANVAS_BG, highlightthickness=0, bd=0, cursor="crosshair")
    canvas.pack(fill="both", expand=True)

    def _w2s(wx, wy):
        return (wx * estado["scale"] + estado["ox"], -wy * estado["scale"] + estado["oy"])

    def _s2w(sx, sy):
        sc = max(estado["scale"], 1e-6)
        return ((sx - estado["ox"]) / sc, (estado["oy"] - sy) / sc)

    def _fit_view():
        w = max(canvas.winfo_width(), 200)
        h = max(canvas.winfo_height(), 200)
        x0, y0, x1, y1 = estado["bbox"]
        dx = max(x1 - x0, 20.0)
        dy = max(y1 - y0, 20.0)
        pad = 30.0
        sc = min((w - 2 * pad) / dx, (h - 2 * pad) / dy)
        sc = max(0.02, min(sc, 25.0))
        estado["scale"] = sc
        estado["ox"] = w * 0.5 - (x0 + x1) * 0.5 * sc
        estado["oy"] = h * 0.5 + (y0 + y1) * 0.5 * sc
        estado["needs_fit"] = False
        _redesenhar_canvas()

    def _atualizar_botoes_acao():
        tem_hist = bool(estado["historico"])
        btn_undo.configure(state="normal" if tem_hist else "disabled")
        tem_bloq = bool(estado["zonas_proibidas"] or estado["pontos_excluidos"])
        btn_limpar.configure(state="normal" if tem_bloq else "disabled")

    def _recalcular_e_desenhar():
        try:
            v = float((var_esp.get() or "").strip().replace(",", "."))
            if 2.0 <= v <= 500.0:
                estado["espacamento"] = v
        except Exception:
            pass

        p244, p245, bloq = _calcular_arranques_puro(
            dados_dwg,
            estado["espacamento"],
            ids_255_ativos=estado["ids_255"],
            zonas_proibidas=estado["zonas_proibidas"],
            pontos_excluidos=estado["pontos_excluidos"],
            tipos_trocados=estado["tipos_trocados"],
        )
        estado["pts_244"] = p244
        estado["pts_245"] = p245
        estado["bloqueados"] = bloq

        tot = len(p244) + len(p245)
        lbl_rodape.configure(
            text=f"Total a gerar: {tot} arranques ({len(p244)} trechos + {len(p245)} intersecções)  •  Espaçamento: {estado['espacamento']:g} cm"
        )
        _atualizar_botoes_acao()
        _redesenhar_canvas()

    def _redesenhar_canvas():
        canvas.delete("all")
        sc = estado["scale"]

        # 1. Alvenarias / paredes excluidas (cinza escuro para contexto da planta)
        for poly in alvenarias:
            pts = []
            for px, py in poly:
                sx, sy = _w2s(px, py)
                pts.extend((sx, sy))
            if len(pts) >= 6:
                canvas.create_polygon(pts, fill="#111827", outline="#334155", width=1.0)

        # 2. Vaos Nivel 255 (janelas / portas)
        for idx, poly in enumerate(poligonos_255):
            ativo = (idx in estado["ids_255"])
            pts = []
            for px, py in poly:
                sx, sy = _w2s(px, py)
                pts.extend((sx, sy))
            if len(pts) >= 6:
                if ativo:
                    canvas.create_polygon(pts, fill="#14532d", outline="#4ade80", width=1.6)
                else:
                    canvas.create_polygon(pts, fill="#1f1a12", outline="#f59e0b", width=1.1, dash=(4, 3))

        # 3. Paredes de concreto (Nivel 240)
        for poly in paredes_240:
            pts = []
            for px, py in poly:
                sx, sy = _w2s(px, py)
                pts.extend((sx, sy))
            if len(pts) >= 6:
                canvas.create_polygon(pts, fill="#0f2922", outline="#22c55e", width=1.4)

        # 4. Zonas proibidas desenhadas pelo usuario
        for rx0, ry0, rx1, ry1 in estado["zonas_proibidas"]:
            sx0, sy1 = _w2s(rx0, ry0)
            sx1, sy0 = _w2s(rx1, ry1)
            canvas.create_rectangle(
                sx0, sy0, sx1, sy1,
                fill="#450a0a", stipple="gray25", outline="#ef4444", width=1.6, dash=(5, 3),
            )

        # 5. Arranques ja existentes no DWG (cinza)
        r_px = max(2.2, min(8.0, RAIO_ARRANQUE * sc))
        for ex, ey in existentes:
            sx, sy = _w2s(ex, ey)
            canvas.create_oval(sx - r_px, sy - r_px, sx + r_px, sy + r_px, fill="#64748b", outline="#94a3b8", width=1.0)

        # 6. Bolinhas bloqueadas (pequeno 'x' vermelho discreto para permitir clicar e reativar)
        xr = max(2.5, min(6.0, r_px * 0.9))
        for bx, by, _lvl in estado["bloqueados"]:
            sx, sy = _w2s(bx, by)
            canvas.create_line(sx - xr, sy - xr, sx + xr, sy + xr, fill="#ef4444", width=1.3)
            canvas.create_line(sx - xr, sy + xr, sx + xr, sy - xr, fill="#ef4444", width=1.3)

        # 7. Novas bolinhas N244 (trechos - ciano)
        for px, py in estado["pts_244"]:
            sx, sy = _w2s(px, py)
            canvas.create_oval(sx - r_px, sy - r_px, sx + r_px, sy + r_px, fill="#38bdf8", outline="#bae6fd", width=1.0)

        # 8. Novas bolinhas N245 (interseccoes - amarelo)
        r_int = max(2.6, min(9.0, r_px * 1.15))
        for px, py in estado["pts_245"]:
            sx, sy = _w2s(px, py)
            canvas.create_oval(sx - r_int, sy - r_int, sx + r_int, sy + r_int, fill="#facc15", outline="#fef08a", width=1.1)

        # 9. Retangulo de selecao em andamento (arraste)
        if estado["sel_rect"] is not None:
            sx0, sy0, sx1, sy1 = estado["sel_rect"]
            cor_r = "#ef4444" if estado["modo"] == "proibir" else ("#facc15" if estado["modo"] == "trocar_tipo" else "#4ade80")
            canvas.create_rectangle(sx0, sy0, sx1, sy1, outline=cor_r, width=1.8, dash=(4, 3))

    # ------------------------------------------------------------------
    # INTERACOES DO CANVAS
    # ------------------------------------------------------------------
    def _on_wheel(ev):
        fator = 1.16 if ev.delta > 0 else (1.0 / 1.16)
        novo = max(0.02, min(estado["scale"] * fator, 35.0))
        f_real = novo / estado["scale"]
        estado["ox"] = ev.x - (ev.x - estado["ox"]) * f_real
        estado["oy"] = ev.y - (ev.y - estado["oy"]) * f_real
        estado["scale"] = novo
        _redesenhar_canvas()

    def _on_left_press(ev):
        estado["sel_rect"] = (ev.x, ev.y, ev.x, ev.y)

    def _on_left_move(ev):
        if estado["sel_rect"] is not None:
            sx0, sy0, _, _ = estado["sel_rect"]
            estado["sel_rect"] = (sx0, sy0, ev.x, ev.y)
            _redesenhar_canvas()

    def _on_left_release(ev):
        if estado["sel_rect"] is None:
            return
        sx0, sy0, sx1, sy1 = estado["sel_rect"]
        estado["sel_rect"] = None
        eh_clique = (math.hypot(sx1 - sx0, sy1 - sy0) < 6.0)
        modo = estado["modo"]

        if eh_clique:
            wx, wy = _s2w(ev.x, ev.y)
            tol_click = max(6.0, 10.0 / max(estado["scale"], 0.05))

            if modo == "incluir_255":
                # Alterna o vao N255 clicado
                for idx, poly in enumerate(poligonos_255):
                    bb = bbs_255[idx]
                    if bb[0] - tol_click <= wx <= bb[2] + tol_click and bb[1] - tol_click <= wy <= bb[3] + tol_click:
                        if _ponto_no_poligono(wx, wy, poly) or _dist_bboxes((wx, wy, wx, wy), bb) <= tol_click * 0.5:
                            _salvar_undo()
                            if idx in estado["ids_255"]:
                                estado["ids_255"].remove(idx)
                            else:
                                estado["ids_255"].add(idx)
                            _recalcular_e_desenhar()
                            return
                _redesenhar_canvas()
                return

            if modo == "proibir":
                # 1. Se clicou em um ponto ja bloqueado individualmente -> reativa!
                for i_ex, (ex, ey) in enumerate(estado["pontos_excluidos"]):
                    if math.hypot(wx - ex, wy - ey) <= tol_click:
                        _salvar_undo()
                        estado["pontos_excluidos"].pop(i_ex)
                        _recalcular_e_desenhar()
                        return
                # 2. Se clicou numa bolinha ativa (244 ou 245) -> exclui aquela bolinha!
                melhor_pt = None
                melhor_d = tol_click
                for px, py in estado["pts_244"] + estado["pts_245"]:
                    d = math.hypot(wx - px, wy - py)
                    if d < melhor_d:
                        melhor_d = d
                        melhor_pt = (px, py)
                if melhor_pt is not None:
                    _salvar_undo()
                    estado["pontos_excluidos"].append(melhor_pt)
                    _recalcular_e_desenhar()
                    return
                # 3. Se clicou num vao N255 ativo -> desativa ele!
                for idx in list(estado["ids_255"]):
                    if _ponto_no_poligono(wx, wy, poligonos_255[idx]):
                        _salvar_undo()
                        estado["ids_255"].remove(idx)
                        _recalcular_e_desenhar()
                        return
                _redesenhar_canvas()
                return

            if modo == "trocar_tipo":
                melhor_pt = None
                melhor_nv = None
                melhor_d = tol_click
                for px, py in estado["pts_244"]:
                    d = math.hypot(wx - px, wy - py)
                    if d < melhor_d:
                        melhor_d = d
                        melhor_pt = (px, py)
                        melhor_nv = NIVEL_INTERSECCAO
                for px, py in estado["pts_245"]:
                    d = math.hypot(wx - px, wy - py)
                    if d < melhor_d:
                        melhor_d = d
                        melhor_pt = (px, py)
                        melhor_nv = NIVEL_ARRANQUE
                if melhor_pt is not None:
                    _salvar_undo()
                    estado["tipos_trocados"].append((melhor_pt[0], melhor_pt[1], melhor_nv))
                    _recalcular_e_desenhar()
                    return
                _redesenhar_canvas()
                return

        # Arraste de janela retangular
        wx0, wy0 = _s2w(sx0, sy0)
        wx1, wy1 = _s2w(sx1, sy1)
        rx0, rx1 = min(wx0, wx1), max(wx0, wx1)
        ry0, ry1 = min(wy0, wy1), max(wy0, wy1)

        if modo == "proibir":
            _salvar_undo()
            estado["zonas_proibidas"].append((rx0, ry0, rx1, ry1))
            _recalcular_e_desenhar()
        elif modo == "incluir_255":
            achou = []
            for idx, bb in enumerate(bbs_255):
                if bb[2] >= rx0 - 3.0 and bb[0] <= rx1 + 3.0 and bb[3] >= ry0 - 3.0 and bb[1] <= ry1 + 3.0:
                    achou.append(idx)
            if achou:
                _salvar_undo()
                for idx in achou:
                    estado["ids_255"].add(idx)
                _recalcular_e_desenhar()
            else:
                _redesenhar_canvas()
        elif modo == "trocar_tipo":
            dentro_244 = [(px, py) for px, py in estado["pts_244"] if rx0 <= px <= rx1 and ry0 <= py <= ry1]
            dentro_245 = [(px, py) for px, py in estado["pts_245"] if rx0 <= px <= rx1 and ry0 <= py <= ry1]
            if dentro_244 or dentro_245:
                _salvar_undo()
                nv_dest = NIVEL_INTERSECCAO if dentro_244 else NIVEL_ARRANQUE
                for px, py in dentro_244 + dentro_245:
                    estado["tipos_trocados"].append((px, py, nv_dest))
                _recalcular_e_desenhar()
            else:
                _redesenhar_canvas()

    def _on_right_press(ev):
        # Em modo proibir, clique direito rapido numa zona vermelha remove a zona; arrastar faz pan!
        estado["pan_drag"] = (ev.x, ev.y, estado["ox"], estado["oy"], True)

    def _on_right_move(ev):
        if estado["pan_drag"] is None:
            return
        x0, y0, ox0, oy0 = estado["pan_drag"][:4]
        if math.hypot(ev.x - x0, ev.y - y0) >= 4.0:
            estado["pan_drag"] = (x0, y0, ox0, oy0, False)
        estado["ox"] = ox0 + (ev.x - x0)
        estado["oy"] = oy0 + (ev.y - y0)
        _redesenhar_canvas()

    def _on_right_release(ev):
        pd = estado["pan_drag"]
        estado["pan_drag"] = None
        if pd is not None and len(pd) == 5 and pd[4]:
            # Clique direito sem arraste: se clicou dentro de uma zona proibida, remove ela
            wx, wy = _s2w(ev.x, ev.y)
            for idx in range(len(estado["zonas_proibidas"]) - 1, -1, -1):
                rx0, ry0, rx1, ry1 = estado["zonas_proibidas"][idx]
                if rx0 <= wx <= rx1 and ry0 <= wy <= ry1:
                    _salvar_undo()
                    estado["zonas_proibidas"].pop(idx)
                    _recalcular_e_desenhar()
                    return

    def _on_mid_press(ev):
        estado["pan_drag"] = (ev.x, ev.y, estado["ox"], estado["oy"])

    def _on_mid_move(ev):
        if estado["pan_drag"] is None:
            return
        x0, y0, ox0, oy0 = estado["pan_drag"][:4]
        estado["ox"] = ox0 + (ev.x - x0)
        estado["oy"] = oy0 + (ev.y - y0)
        _redesenhar_canvas()

    def _on_mid_release(_ev):
        estado["pan_drag"] = None

    canvas.bind("<MouseWheel>", _on_wheel)
    canvas.bind("<ButtonPress-1>", _on_left_press)
    canvas.bind("<B1-Motion>", _on_left_move)
    canvas.bind("<ButtonRelease-1>", _on_left_release)
    canvas.bind("<ButtonPress-2>", _on_mid_press)
    canvas.bind("<B2-Motion>", _on_mid_move)
    canvas.bind("<ButtonRelease-2>", _on_mid_release)
    canvas.bind("<ButtonPress-3>", _on_right_press)
    canvas.bind("<B3-Motion>", _on_right_move)
    canvas.bind("<ButtonRelease-3>", _on_right_release)
    canvas.bind("<Double-Button-2>", lambda _e: _fit_view())
    canvas.bind("<Configure>", lambda _e: _fit_view() if estado["needs_fit"] else _redesenhar_canvas())

    def _agendar_recalc(*_args):
        if estado["after_id"] is not None:
            try:
                root.after_cancel(estado["after_id"])
            except Exception:
                pass
        estado["after_id"] = root.after(90, _recalcular_e_desenhar)

    var_esp.trace_add("write", _agendar_recalc)
    root.bind("<Control-z>", _desfazer)
    root.bind("<Control-Z>", _desfazer)
    root.bind("<Escape>", _cancelar)
    root.protocol("WM_DELETE_WINDOW", _cancelar)

    _set_modo("proibir")
    root.after(40, lambda: (_recalcular_e_desenhar(), _fit_view()))

    try:
        root.lift()
        root.focus_force()
    except Exception:
        pass
    try:
        root.mainloop()
    finally:
        try:
            tk._default_root = None
        except Exception:
            pass
    return resultado["dados"]


def _abrir_preview_arranque(dados_dwg, valor_padrao=30.0):
    """Abre a janela de pre-visualizacao interativa em processo pythonw isolado."""
    py_exe = _localizar_pythonw()
    script_path = os.path.abspath(__file__)
    if py_exe and os.path.exists(script_path):
        pasta_temp = os.environ.get("TEMP", os.path.dirname(script_path))
        pid = os.getpid()
        json_in = os.path.join(pasta_temp, "g3_arranque_prev_in_%d.json" % pid)
        json_out = os.path.join(pasta_temp, "g3_arranque_prev_out_%d.json" % pid)
        for p in (json_in, json_out):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass
        try:
            with open(json_in, "w", encoding="utf-8") as fp:
                json.dump({"dados_dwg": dados_dwg, "valor_padrao": float(valor_padrao)}, fp)
            creationflags = 0x08000000  # CREATE_NO_WINDOW
            subprocess.run(
                [py_exe, script_path, "--dialog-arranque-preview", json_in, json_out],
                cwd=os.path.dirname(script_path),
                creationflags=creationflags,
                check=False,
            )
            if os.path.exists(json_out):
                with open(json_out, "r", encoding="utf-8") as fp:
                    return json.load(fp)
            return None
        except Exception:
            pass
        finally:
            for p in (json_in, json_out):
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass

    return _executar_dialogo_preview_tk(dados_dwg, valor_padrao=valor_padrao)


# ==============================================================================
# GEOMETRIA DE PAREDES DE CONCRETO, EIXOS E INTERSECCOES
# ==============================================================================
def _limpar_poligono(pts, tol=0.2):
    out = []
    for x, y in pts:
        if not out or math.hypot(x - out[-1][0], y - out[-1][1]) > tol:
            out.append((float(x), float(y)))
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol:
        out.pop()

    mudou = True
    while mudou and len(out) >= 3:
        mudou = False
        novo = []
        n = len(out)
        for i in range(n):
            p0 = out[(i - 1) % n]
            p1 = out[i]
            p2 = out[(i + 1) % n]
            v1 = (p1[0] - p0[0], p1[1] - p0[1])
            v2 = (p2[0] - p1[0], p2[1] - p1[1])
            l1 = math.hypot(*v1)
            l2 = math.hypot(*v2)
            if l1 < tol or l2 < tol:
                mudou = True
                continue
            cross = abs(v1[0] * v2[1] - v1[1] * v2[0]) / (l1 * l2)
            dot = (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)
            if cross < 0.005 and dot > 0:
                mudou = True
                continue
            novo.append(p1)
        out = novo
    return out


def _ponto_no_poligono(px, py, poly):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _bbox_poligono(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return (min(xs), min(ys), max(xs), max(ys))


def _dist_bboxes(b1, b2):
    dx = max(0.0, max(b1[0] - b2[2], b2[0] - b1[2]))
    dy = max(0.0, max(b1[1] - b2[3], b2[1] - b1[3]))
    return math.hypot(dx, dy)


def detectar_paredes_concreto(dwg, regioes_255=None):
    """
    Retorna (paredes_concreto, todos_255, existentes, qtd_255_selecionados):
      - paredes_concreto: TODOS os poligonos limpos do nivel 240 sem hachura de
        alvenaria (nivel 246) + os poligonos do nivel 255 (janelas/vaos) que
        interceptarem alguma das regioes selecionadas pelo usuario.
      - todos_255: todos os poligonos do nivel 255 (usados tambem para detectar
        interseccoes T/L precisas quando uma parede encontra uma janela/porta).
      - existentes: lista de (xc, yc) dos circulos ja existentes nos niveis 244 e 245.
    """
    regioes_255 = regioes_255 or []
    poligonos_240 = []
    poligonos_255 = []
    medios_excluir = []
    insts_249 = []
    existentes = []

    it = dwg.iterator
    it.Begin()
    while True:
        t = it.Next()
        if t == TQSDwg.DWGTYPE_EOF:
            break
        lvl = it.level
        if lvl == NIVEL_PAREDE and t == TQSDwg.DWGTYPE_POLYLINE:
            poly = _limpar_poligono(list(it.xy))
            if len(poly) >= 4:
                poligonos_240.append(poly)
        elif lvl == NIVEL_VAO_255 and t == TQSDwg.DWGTYPE_POLYLINE:
            poly = _limpar_poligono(list(it.xy))
            if len(poly) >= 4:
                poligonos_255.append(poly)
        elif lvl in (NIVEL_ALVENARIA, NIVEL_HACHURA_EXCLUIR) and t == TQSDwg.DWGTYPE_LINE:
            medios_excluir.append(((it.x1 + it.x2) * 0.5, (it.y1 + it.y2) * 0.5))
        elif lvl == NIVEL_HACHURA_EXCLUIR and t == TQSDwg.DWGTYPE_POLYLINE:
            xs = [p[0] for p in it.xy]
            ys = [p[1] for p in it.xy]
            if xs:
                medios_excluir.append(((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5))
        elif lvl == NIVEL_HACHURA_EXCLUIR and t == TQSDwg.DWGTYPE_BLOCKBEGIN:
            bname = getattr(it, "blockName", "") or ""
            if bname:
                insts_249.append((bname, float(it.x1), float(it.y1)))
        elif lvl in (NIVEL_ARRANQUE, NIVEL_INTERSECCAO) and t == TQSDwg.DWGTYPE_CIRCLE:
            existentes.append((float(it.xc), float(it.yc)))

    # Resolve centros das hachuras em bloco do Nivel 249 (paredes/guarda-corpos sem arranque)
    if insts_249:
        base_pt = {}
        for bname, ox, oy in insts_249:
            if bname not in base_pt:
                base_pt[bname] = (ox, oy)
        blk_bbs = {}
        for bname in base_pt:
            try:
                xs, ys = [], []
                it.SetBlockPosition(bname)
                while True:
                    t = it.Next()
                    if t in (TQSDwg.DWGTYPE_EOF, TQSDwg.DWGTYPE_BLOCKEND):
                        break
                    if t == TQSDwg.DWGTYPE_LINE:
                        xs.extend([it.x1, it.x2])
                        ys.extend([it.y1, it.y2])
                    elif t == TQSDwg.DWGTYPE_POLYLINE:
                        for px, py in it.xy:
                            xs.append(px)
                            ys.append(py)
                if xs:
                    blk_bbs[bname] = (min(xs), min(ys), max(xs), max(ys))
            except Exception:
                pass
        for bname, ox, oy in insts_249:
            if bname in blk_bbs:
                bx0, by0, bx1, by1 = blk_bbs[bname]
                ox0, oy0 = base_pt[bname]
                dx, dy = ox - ox0, oy - oy0
                medios_excluir.append((0.5 * (bx0 + bx1) + dx, 0.5 * (by0 + by1) + dy))

    def _estritamente_dentro(px, py, poly, marg=1.5):
        if not _ponto_no_poligono(px, py, poly):
            return False
        n_p = len(poly)
        for i in range(n_p):
            if _dist_ponto_seg(px, py, poly[i], poly[(i + 1) % n_p]) < marg:
                return False
        return True

    alvenarias_bb = []
    alvenarias_polys = []
    candidatas_concreto = []

    for poly in poligonos_240:
        bb = _bbox_poligono(poly)
        x0, y0, x1, y1 = bb
        # Exige que o ponto da hachura (246/249) esteja ESTRITAMENTE dentro do poligono
        # (a pelo menos 1.5 cm de qualquer aresta) para que linhas de hachura na aresta
        # compartilhada (mesmo em paredes em L) nunca excluam uma parede de concreto vizinha!
        marg = 1.5
        tem_hachura_excl = False
        for mx, my in medios_excluir:
            if (x0 + marg) <= mx <= (x1 - marg) and (y0 + marg) <= my <= (y1 - marg):
                if _estritamente_dentro(mx, my, poly, marg=marg):
                    tem_hachura_excl = True
                    break
        if tem_hachura_excl:
            alvenarias_bb.append(bb)
            alvenarias_polys.append(poly)
        else:
            candidatas_concreto.append((poly, bb))

    # Filtra pequenos tocos isolados (< 40 cm) colados em paredes de alvenaria
    paredes_240 = []
    for poly, bb in candidatas_concreto:
        larg_max = max(bb[2] - bb[0], bb[3] - bb[1])
        if larg_max < 40.0 and any(_dist_bboxes(bb, abb) <= 15.0 for abb in alvenarias_bb):
            alvenarias_polys.append(poly)
            continue
        paredes_240.append(poly)

    # Inclui apenas os poligonos do Nivel 255 que o usuario selecionou (janelas)
    paredes_concreto = list(paredes_240)
    qtd_255_sel = 0
    if regioes_255:
        for poly in poligonos_255:
            bb = _bbox_poligono(poly)
            selecionado = False
            for rx0, ry0, rx1, ry1 in regioes_255:
                if bb[2] >= rx0 and bb[0] <= rx1 and bb[3] >= ry0 and bb[1] <= ry1:
                    selecionado = True
                    break
            if selecionado:
                paredes_concreto.append(poly)
                qtd_255_sel += 1

    return paredes_concreto, paredes_240, poligonos_255, existentes, qtd_255_sel, alvenarias_polys


def extrair_dados_preview_arranque(dwg):
    """Extrai poligonos (N240, N255, alvenarias) e arranques existentes do DWG para pre-visualizacao."""
    _, paredes_240, poligonos_255, existentes, _, alvenarias = detectar_paredes_concreto(dwg, regioes_255=[])
    return {
        "paredes_240": paredes_240,
        "poligonos_255": poligonos_255,
        "alvenarias": alvenarias,
        "existentes": existentes,
    }


def extrair_eixos_parede(poly, min_thk=ESPESSURA_MIN_CM, max_thk=ESPESSURA_MAX_CM):
    """
    Extrai os segmentos de eixo central de um poligono de parede de concreto,
    pareando faces paralelas opostas e estendendo cantos (L/T/U) ate o encontro.
    Rejeita pares falsos de topos (end-caps) menores que a espessura.
    Retorna lista de ((x1, y1), (x2, y2), espessura).
    """
    n = len(poly)
    if n < 4:
        return []

    edges = []
    for i in range(n):
        a = poly[i]
        b = poly[(i + 1) % n]
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        L = math.hypot(dx, dy)
        if L >= 1.5:
            edges.append((a, b, dx / L, dy / L, L))

    candidatos = []
    for i in range(len(edges)):
        a1, b1, ux1, uy1, L1 = edges[i]
        nx1, ny1 = -uy1, ux1
        for j in range(i + 1, len(edges)):
            a2, b2, ux2, uy2, L2 = edges[j]
            if ux1 * ux2 + uy1 * uy2 > -0.995:
                continue
            d_perp = (a2[0] - a1[0]) * nx1 + (a2[1] - a1[1]) * ny1
            thk = abs(d_perp)
            if thk < min_thk or thk > max_thk:
                continue
            # Evita parear dois topos curtos (end-caps) como se fossem faces de parede
            if max(L1, L2) < thk * 0.95:
                continue

            t2_a = (a2[0] - a1[0]) * ux1 + (a2[1] - a1[1]) * uy1
            t2_b = (b2[0] - a1[0]) * ux1 + (b2[1] - a1[1]) * uy1
            t2_0, t2_1 = min(t2_a, t2_b), max(t2_a, t2_b)
            ov0 = max(0.0, t2_0)
            ov1 = min(L1, t2_1)
            if ov1 - ov0 < 1.5:
                continue

            ox = nx1 * (d_perp * 0.5)
            oy = ny1 * (d_perp * 0.5)
            dentro = True
            for frac in (0.25, 0.50, 0.75):
                tf = ov0 + (ov1 - ov0) * frac
                if not _ponto_no_poligono(a1[0] + ux1 * tf + ox, a1[1] + uy1 * tf + oy, poly):
                    dentro = False
                    break
            if not dentro:
                continue

            p_ini = (a1[0] + ux1 * ov0 + ox, a1[1] + uy1 * ov0 + oy)
            p_fim = (a1[0] + ux1 * ov1 + ox, a1[1] + uy1 * ov1 + oy)

            ext_ini = (p_ini[0] - ux1 * (thk * 0.5), p_ini[1] - uy1 * (thk * 0.5))
            if _ponto_no_poligono(ext_ini[0], ext_ini[1], poly):
                p_ini = ext_ini
            ext_fim = (p_fim[0] + ux1 * (thk * 0.5), p_fim[1] + uy1 * (thk * 0.5))
            if _ponto_no_poligono(ext_fim[0], ext_fim[1], poly):
                p_fim = ext_fim

            candidatos.append((p_ini, p_fim, thk))

    return candidatos


def _dist_ponto_seg(px, py, a, b):
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 < 1e-9:
        return math.hypot(px - a[0], py - a[1])
    t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / l2))
    proj_x = a[0] + t * dx
    proj_y = a[1] + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def detectar_interseccoes(segmentos_240, segmentos_255_aux=None, poligonos_240=None):
    """
    Detecta todos os pontos de interseccao (L, T, +) entre segmentos de eixo
    nao paralelos, incluindo encontros em T com vaos do nivel 255, garantindo
    que o ponto caia efetivamente dentro de uma parede de concreto (nivel 240).
    """
    segmentos_255_aux = segmentos_255_aux or []
    poligonos_240 = poligonos_240 or []
    bbs_240 = [(_bbox_poligono(p), p) for p in poligonos_240]

    def _dentro_algum_240(px, py):
        if not bbs_240:
            return True
        for bb, poly in bbs_240:
            if bb[0] - 2.0 <= px <= bb[2] + 2.0 and bb[1] - 2.0 <= py <= bb[3] + 2.0:
                if _ponto_no_poligono(px, py, poly):
                    return True
        return False

    todos = [(s[0], s[1], s[2], True) for s in segmentos_240] + [
        (s[0], s[1], s[2], False) for s in segmentos_255_aux
    ]

    brutos = []
    n = len(todos)
    for i in range(n):
        a1, b1, t1, eh240_1 = todos[i]
        dx1, dy1 = b1[0] - a1[0], b1[1] - a1[1]
        l1 = math.hypot(dx1, dy1)
        if l1 < 1.0:
            continue
        ux1, uy1 = dx1 / l1, dy1 / l1
        for j in range(i + 1, n):
            a2, b2, t2, eh240_2 = todos[j]
            if not (eh240_1 or eh240_2):
                continue
            dx2, dy2 = b2[0] - a2[0], b2[1] - a2[1]
            l2 = math.hypot(dx2, dy2)
            if l2 < 1.0:
                continue
            ux2, uy2 = dx2 / l2, dy2 / l2
            cross = ux1 * uy2 - uy1 * ux2
            if abs(cross) < 0.34:  # paralelos (< ~20 graus)
                continue
            rx, ry = a2[0] - a1[0], a2[1] - a1[1]
            s = (rx * uy2 - ry * ux2) / cross
            r = (rx * uy1 - ry * ux1) / cross
            ext = max(25.0, max(t1, t2) * 1.5 + 8.0)
            if -ext <= s <= l1 + ext and -ext <= r <= l2 + ext:
                ix = a1[0] + s * ux1
                iy = a1[1] + s * uy1
                if _dentro_algum_240(ix, iy):
                    brutos.append((ix, iy))

    # Deduplica interseccoes proximas (< 10 cm)
    unicas = []
    for px, py in brutos:
        if not any(math.hypot(px - ox, py - oy) < 10.0 for ox, oy in unicas):
            unicas.append((px, py))
    return unicas


def gerar_pontos_arranque(segmentos, espacamento, existentes=None, interseccoes_pre=None):
    """
    Retorna (pontos_244, pontos_245):
      - pontos_245: bolinhas de interseccao (cantos L, encontros T e cruzamentos +).
      - pontos_244: bolinhas uniformemente distribuidas ao longo de cada sub-trecho
        reto entre interseccoes/pontas livres.
    Nao duplica bolinhas onde ja existem arranques (nivel 244/245).
    """
    existentes = existentes or []

    def _perto_de(px, py, lista, tol):
        for ox, oy in lista:
            if abs(px - ox) < tol and abs(py - oy) < tol:
                if math.hypot(px - ox, py - oy) < tol:
                    return True
        return False

    # 1. Interseccoes (Nivel 245)
    interseccoes_todas = interseccoes_pre if interseccoes_pre is not None else detectar_interseccoes(segmentos)

    tol_exist = max(6.0, espacamento * 0.65)
    tol_inter_dup = max(6.0, espacamento * 0.40)
    tol_novo = max(3.5, min(RAIO_ARRANQUE * 1.6, espacamento * 0.35))

    pontos_245 = []
    for ix, iy in interseccoes_todas:
        if _perto_de(ix, iy, existentes, tol_exist):
            continue
        if not _perto_de(ix, iy, pontos_245, 8.0):
            pontos_245.append((ix, iy))

    # 2. Distribui bolinhas do Nivel 244 em cada sub-trecho entre interseccoes/pontas
    brutos_244 = []
    for a, b, thk in segmentos:
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        L = math.hypot(dx, dy)
        if L < 1.0:
            continue
        ux, uy = dx / L, dy / L
        ext = thk + 6.0

        # Projeta interseccoes que pertencem a este segmento para dividir em sub-trechos limpos
        quebras = []
        for ix, iy in interseccoes_todas:
            vx, vy = ix - a[0], iy - a[1]
            proj = vx * ux + vy * uy
            perp = abs(-vx * uy + vy * ux)
            if perp <= max(thk * 0.6, 8.0) and -ext <= proj <= L + ext:
                quebras.append(proj)

        quebras.sort()
        # Agrupa quebras muito proximas
        quebras_limpas = []
        for q in quebras:
            if not quebras_limpas or abs(q - quebras_limpas[-1]) > 8.0:
                quebras_limpas.append(q)

        recuo = min(thk * 0.5, 6.0)
        # Define inicio e fim efetivos do segmento
        nos = []
        tem_ini_inter = bool(quebras_limpas and quebras_limpas[0] <= recuo + 8.0)
        tem_fim_inter = bool(quebras_limpas and quebras_limpas[-1] >= L - recuo - 8.0)

        if not tem_ini_inter:
            nos.append((recuo, False))
        for q in quebras_limpas:
            nos.append((q, True))
        if not tem_fim_inter:
            nos.append((L - recuo, False))

        nos.sort(key=lambda item: item[0])

        # Se so ha 1 no (parede curtissima), coloca no meio se nao for interseccao
        if len(nos) < 2:
            if len(nos) == 1 and not nos[0][1]:
                mid_d = 0.5 * L
                brutos_244.append((a[0] + ux * mid_d, a[1] + uy * mid_d))
            continue

        for k_seg in range(len(nos) - 1):
            d0, eh_inter0 = nos[k_seg]
            d1, eh_inter1 = nos[k_seg + 1]
            L_sub = d1 - d0
            if L_sub <= 1.0:
                continue
            n_esp = max(1, int(math.ceil(L_sub / espacamento)))
            passo = L_sub / float(n_esp)
            for k in range(n_esp + 1):
                if k == 0 and eh_inter0:
                    continue
                if k == n_esp and eh_inter1:
                    continue
                dist = d0 + k * passo
                if dist < -1.0 or dist > L + 1.0:
                    continue
                brutos_244.append((a[0] + ux * dist, a[1] + uy * dist))

    # 3. Filtra existentes, proximidade de interseccoes 245 e duplicatas
    pontos_244 = []
    for px, py in brutos_244:
        if _perto_de(px, py, existentes, tol_exist):
            continue
        if _perto_de(px, py, interseccoes_todas, tol_inter_dup):
            continue
        if not _perto_de(px, py, pontos_244, tol_novo):
            pontos_244.append((px, py))

    return pontos_244, pontos_245


# ==============================================================================
# MARCACAO INTERATIVA DAS REGIOES PERMITIDAS (RUBBERBAND RETANGULAR NATIVO)
# ==============================================================================
def _desenhar_retangulo_temporario(dwg, x0, y0, x1, y1):
    """Desenha um retangulo temporario verde tracejado (estilo 1, cor 3) para sinalizar a regiao."""
    dwg.draw.level = NIVEL_ARRANQUE
    dwg.draw.color = 3
    dwg.draw.style = 1
    dwg.draw.PolyStart()
    dwg.draw.PolyEnterPoint(x0, y0)
    dwg.draw.PolyEnterPoint(x1, y0)
    dwg.draw.PolyEnterPoint(x1, y1)
    dwg.draw.PolyEnterPoint(x0, y1)
    dwg.draw.PolyEnterPoint(x0, y0)
    dwg.draw.Polyline()


def _marcar_regioes_interativo(eag, tqsjan, dwg):
    """
    Loop interativo estavel no EAG usando janela retangular nativa (GetSecondPoint):
      - Clique 1: 1o canto da regiao ONDE PODE TER arranque (ou <Esc>/<Enter>/Botao Dir. = EXECUTAR).
      - Clique 2: arrasta o retangulo azul nativo do TQS e clica o 2o canto.
        (Se cancelar no clique 2, cancela apenas aquela regiao e continua marcando.)
    Remove todos os retangulos temporarios antes de retornar.
    """
    regioes = []
    tem_marcador = False

    eag.msg.Print(
        "Locacao de Arranque: selecione com janela retangular (2 cliques) os Niveis 255 (janelas) ONDE PODE TER arranque. "
        "Pressione <Esc>, <Enter> ou Botao Direito quando terminar para EXECUTAR."
    )

    try:
        while True:
            idx = len(regioes) + 1
            icod1, x1, y1 = eag.locate.GetPoint(
                tqsjan,
                "Selecao %d (N255 onde PODE ter): 1o canto (<Esc>/<Enter>/Botao Dir. = EXECUTAR)" % idx
            )
            if icod1 != 1:
                break

            try:
                icod2, x2, y2 = eag.locate.GetSecondPoint(
                    tqsjan,
                    float(x1), float(y1),
                    TQSEag.EAG_RUBRETANG,
                    TQSEag.EAG_RUBRET_JANW,
                    "Selecao %d: clique o 2o canto (<Esc> cancela esta selecao)" % idx
                )
            except Exception:
                icod2, x2, y2 = eag.locate.GetPoint(
                    tqsjan,
                    "Selecao %d: 2o canto (<Esc> cancela esta selecao)" % idx
                )

            if icod2 != 1:
                eag.msg.Print("  Selecao %d cancelada. Selecione novamente ou <Esc>/<Enter> para EXECUTAR." % idx)
                continue

            x0, xf = min(float(x1), float(x2)), max(float(x1), float(x2))
            y0, yf = min(float(y1), float(y2)), max(float(y1), float(y2))
            if abs(xf - x0) < 1.0 and abs(yf - y0) < 1.0:
                continue

            # Margem de 3 cm para garantir captura do eixo mesmo clicando na face da parede
            regioes.append((x0 - 3.0, y0 - 3.0, xf + 3.0, yf + 3.0))

            _desenhar_retangulo_temporario(dwg, x0, y0, xf, yf)
            tem_marcador = True
            try:
                tqsjan.Regen()
            except Exception:
                pass
            eag.msg.Print("  Regiao %d marcada! Marque outra ou <Esc>/<Enter>/Botao Dir. para EXECUTAR." % idx)
    finally:
        # Remove todos os retangulos temporarios (nivel 244, cor 3, estilo 1)
        if tem_marcador:
            pos_apagar = []
            dwg.iterator.Begin()
            while True:
                t = dwg.iterator.Next()
                if t == TQSDwg.DWGTYPE_EOF:
                    break
                if (
                    dwg.iterator.inBlock == 0
                    and dwg.iterator.level == NIVEL_ARRANQUE
                    and dwg.iterator.color == 3
                    and dwg.iterator.style == 1
                    and t == TQSDwg.DWGTYPE_POLYLINE
                ):
                    pos_apagar.append(int(dwg.iterator.GetElementReadPosition()))
            for p in sorted(pos_apagar, reverse=True):
                try:
                    dwg.edit.Erase(p)
                except Exception:
                    pass
            try:
                tqsjan.Regen()
            except Exception:
                pass

    return regioes


# ==============================================================================
# EXECUCAO PRINCIPAL DO PLUGIN
# ==============================================================================
def _mesclar_segmentos_colineares(segmentos, tol_perp=3.0, tol_gap=4.0):
    """
    Mescla segmentos colineares que se encostam ou se sobrepoem (ex: parede N240 +
    janela N255 selecionada + parede N240) em um unico eixo continuo, para que o
    espacamento siga uniforme sem acumular bolinhas nas emendas.
    Portas (N255 nao selecionadas) deixam vao > tol_gap e permanecem separadas.
    """
    itens = []
    for a, b, thk in segmentos:
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        L = math.hypot(dx, dy)
        if L < 1.0:
            continue
        ux, uy = dx / L, dy / L
        # Padroniza direcao canonica (ux > 0, ou ux == 0 e uy > 0)
        if ux < -1e-6 or (abs(ux) <= 1e-6 and uy < 0):
            ux, uy = -ux, -uy
            a, b = b, a
        itens.append((a, b, ux, uy, thk))

    grupos = []
    for a, b, ux, uy, thk in itens:
        colocado = False
        for g in grupos:
            g_ux, g_uy, g_orig = g["u"][0], g["u"][1], g["orig"]
            if abs(ux * g_uy - uy * g_ux) > 0.03:
                continue
            perp = abs(-(a[0] - g_orig[0]) * g_uy + (a[1] - g_orig[1]) * g_ux)
            if perp <= tol_perp:
                t0 = (a[0] - g_orig[0]) * g_ux + (a[1] - g_orig[1]) * g_uy
                t1 = (b[0] - g_orig[0]) * g_ux + (b[1] - g_orig[1]) * g_uy
                g["ints"].append((min(t0, t1), max(t0, t1), thk))
                colocado = True
                break
        if not colocado:
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            grupos.append({"u": (ux, uy), "orig": a, "ints": [(0.0, L, thk)]})

    mesclados = []
    for g in grupos:
        ux, uy = g["u"]
        ox, oy = g["orig"]
        ints = sorted(g["ints"], key=lambda x: x[0])
        cur_t0, cur_t1, cur_thk = ints[0]
        for t0, t1, thk in ints[1:]:
            if t0 <= cur_t1 + tol_gap:
                cur_t1 = max(cur_t1, t1)
                cur_thk = min(cur_thk, thk)
            else:
                p0 = (ox + ux * cur_t0, oy + uy * cur_t0)
                p1 = (ox + ux * cur_t1, oy + uy * cur_t1)
                mesclados.append((p0, p1, cur_thk))
                cur_t0, cur_t1, cur_thk = t0, t1, thk
        p0 = (ox + ux * cur_t0, oy + uy * cur_t0)
        p1 = (ox + ux * cur_t1, oy + uy * cur_t1)
        mesclados.append((p0, p1, cur_thk))

    return mesclados


def executar_locacao_arranque(dwg, espacamento, regioes_255=None):
    """
    Executa a deteccao de paredes de concreto (Nivel 240) + vaos do Nivel 255
    selecionados pelo usuario e desenha:
      - Nivel 244 (por nivel, r=2.5 cm) nos trechos retos
      - Nivel 245 (por nivel, r=2.5 cm) nas interseccoes L, T, +
    Retorna (qtd_244, qtd_245, qtd_paredes, qtd_255_sel).
    """
    paredes, paredes_240, todos_255, existentes, qtd_255_sel, _ = detectar_paredes_concreto(
        dwg, regioes_255=regioes_255
    )
    if not paredes:
        return 0, 0, 0, 0

    segs_240 = []
    for poly in paredes_240:
        segs_240.extend(extrair_eixos_parede(poly))

    segs_255_aux = []
    for poly in todos_255:
        segs_255_aux.extend(extrair_eixos_parede(poly))

    interseccoes = detectar_interseccoes(
        segs_240, segmentos_255_aux=segs_255_aux, poligonos_240=paredes_240
    )

    todos_segmentos = []
    for poly in paredes:
        todos_segmentos.extend(extrair_eixos_parede(poly))
    todos_segmentos = _mesclar_segmentos_colineares(todos_segmentos)

    pontos_244, pontos_245 = gerar_pontos_arranque(
        todos_segmentos, espacamento, existentes=existentes, interseccoes_pre=interseccoes
    )

    if pontos_244:
        dwg.draw.level = NIVEL_ARRANQUE
        dwg.draw.color = COR_POR_NIVEL
        dwg.draw.style = ESTILO_POR_NIVEL
        for px, py in pontos_244:
            dwg.draw.Circle(px, py, RAIO_ARRANQUE)

    if pontos_245:
        dwg.draw.level = NIVEL_INTERSECCAO
        dwg.draw.color = COR_POR_NIVEL
        dwg.draw.style = ESTILO_POR_NIVEL
        for px, py in pontos_245:
            dwg.draw.Circle(px, py, RAIO_ARRANQUE)

    return len(pontos_244), len(pontos_245), len(paredes), qtd_255_sel


def meucmd(eag, tqsjan):
    """Ponto de entrada chamado pelo TQS EAG / Painel Lateral G3."""
    try:
        dwg = tqsjan.dwg

        # 1. Extrai paredes de concreto (N240), vaos (N255), alvenarias e existentes do DWG
        dados_dwg = extrair_dados_preview_arranque(dwg)
        if not dados_dwg["paredes_240"] and not dados_dwg["poligonos_255"]:
            msg = "Nenhuma parede de concreto (Nível 240 sem alvenaria) encontrada neste desenho."
            eag.msg.Print("G3 Plugins: " + msg)
            ctypes.windll.user32.MessageBoxW(0, msg, "G3 Plugins - Locação de Arranque", 0x40)
            return

        # 2. Abre a pre-visualizacao interativa (espacamento + zonas proibidas + vaos N255)
        res = _abrir_preview_arranque(dados_dwg, valor_padrao=30.0)
        if not res:
            eag.msg.Print("G3 Plugins: Locacao de Arranque cancelada.")
            return

        pontos_244 = res.get("pontos_244") or []
        pontos_245 = res.get("pontos_245") or []
        espacamento = float(res.get("espacamento", 30.0))
        qtd_paredes = int(res.get("qtd_paredes", len(dados_dwg["paredes_240"])))
        qtd_255_sel = int(res.get("qtd_255_sel", 0))
        qtd_bloq = int(res.get("qtd_bloqueados", 0))

        # 3. Inicia rastreamento de Undo universal (so as bolinhas finais)
        try:
            import g3_undo
            snap_antes = g3_undo.capturar_snapshot(dwg)
        except Exception:
            g3_undo = None
            snap_antes = None

        if pontos_244:
            dwg.draw.level = NIVEL_ARRANQUE
            dwg.draw.color = COR_POR_NIVEL
            dwg.draw.style = ESTILO_POR_NIVEL
            for px, py in pontos_244:
                dwg.draw.Circle(float(px), float(py), RAIO_ARRANQUE)

        if pontos_245:
            dwg.draw.level = NIVEL_INTERSECCAO
            dwg.draw.color = COR_POR_NIVEL
            dwg.draw.style = ESTILO_POR_NIVEL
            for px, py in pontos_245:
                dwg.draw.Circle(float(px), float(py), RAIO_ARRANQUE)

        qtd_244 = len(pontos_244)
        qtd_245 = len(pontos_245)
        total = qtd_244 + qtd_245

        if g3_undo is not None and snap_antes is not None and total > 0:
            try:
                g3_undo.registrar_diff(dwg, tqsjan, snap_antes, "Locação de Arranque")
            except Exception:
                pass

        try:
            tqsjan.Regen()
        except Exception:
            pass

        eag.msg.Print(
            "G3 Plugins: Locacao de Arranque concluida! %d trechos (N244) + %d interseccoes (N245) "
            "em %d parede(s) (%d N255 incluidos, %d bloqueados, esp=%g cm)."
            % (qtd_244, qtd_245, qtd_paredes, qtd_255_sel, qtd_bloq, espacamento)
        )
        eag.msg.PrintStatus("Locacao de Arranque: %d (N244) + %d (N245)!" % (qtd_244, qtd_245))

    except Exception as e:
        traceback.print_exc()
        try:
            if TQSUtil is not None:
                TQSUtil.ShowException(e)
        except Exception:
            pass


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--dialog-arranque-preview":
        in_path = sys.argv[2]
        out_path = sys.argv[3]
        if os.path.exists(in_path):
            with open(in_path, "r", encoding="utf-8") as _fi:
                _payload = json.load(_fi)
            _res = _executar_dialogo_preview_tk(
                _payload.get("dados_dwg") or {},
                valor_padrao=float(_payload.get("valor_padrao", 30.0)),
            )
            if _res is not None:
                with open(out_path, "w", encoding="utf-8") as _fo:
                    json.dump(_res, _fo)
