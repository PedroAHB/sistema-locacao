"""Testes: relógio errado do computador (app/relogio.py; login em app/auth.py; faixa de aviso em app/routers/relogio.py e app/static/js/relogio.js). Achado DAT-07 do teste de datas de
19/10/2026.

Um relógio adiantado derrubava o login de todos e, pior, o login criado nessa hora continuava valendo por quase o tempo do adiantamento depois de corrigido o relógio (1 ano de relógio
adiantado = 1 ano de login; o normal é 15 dias). Decisão do dono (20/10): o login criado com data do futuro (mais de 10 minutos à frente do relógio de agora) deixa de valer, e toda tela
compara o relógio do navegador com o do servidor e avisa quando passam de 10 minutos de diferença. O aviso de backup do Dashboard fica como era (não foi ampliado).

Sobe o sistema inteiro com um banco temporário; nunca toca o banco real.

Rodar com:
    python -m unittest tests.test_relogio_errado
"""
import json
import re
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import auth, backup, relogio
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent
DIA = 86400


def _com_o_relogio_em(segundos_a_frente):
    """Dentro do bloco, o relógio do servidor está `segundos_a_frente` segundos adiantado (negativo = atrasado)."""
    return mock.patch("app.auth.time.time", return_value=time.time() + segundos_a_frente)


class TestLoginCriadoComODataDoFuturo(BaseComServidor):
    def _entrar_com_o_relogio_em(self, segundos_a_frente):
        with _com_o_relogio_em(segundos_a_frente):
            token = auth.criar_sessao("admin")
            valia_na_hora = auth.usuario_da_sessao(token)
        return token, valia_na_hora

    def test_login_de_agora_vale(self):
        token = auth.criar_sessao("admin")
        self.assertEqual(auth.usuario_da_sessao(token), "admin")

    def test_relogio_adiantado_1_ano_o_login_vale_na_hora_mas_deixa_de_valer_quando_o_relogio_e_corrigido(self):
        token, valia_na_hora = self._entrar_com_o_relogio_em(365 * DIA)
        self.assertEqual(valia_na_hora, "admin")                                                # com o relógio errado ele funciona (senão ninguém entraria)
        self.assertIsNone(auth.usuario_da_sessao(token))                                        # corrigido o relógio: não vale 1 ano
        resposta = self._pedido("GET", "/", cabecalhos_extras={"Cookie": f"locacao_sessao={token}"})
        self.assertEqual((resposta.status, resposta.caminho), (303, "/login"))

    def test_a_tolerancia_e_de_10_minutos(self):
        for minutos, vale in ((0, True), (9, True), (10, True), (11, False), (60, False), (8 * 24 * 60, False)):
            with self.subTest(minutos=minutos):
                token, _ = self._entrar_com_o_relogio_em(minutos * 60)
                self.assertEqual(auth.usuario_da_sessao(token), "admin" if vale else None)

    def test_relogio_atrasado_deixa_de_valer_o_login_feito_antes_e_volta_quando_o_relogio_e_corrigido(self):
        token = auth.criar_sessao("admin")
        with _com_o_relogio_em(-365 * DIA):
            self.assertIsNone(auth.usuario_da_sessao(token))                                    # para o relógio atrasado, o login é "do futuro"
        self.assertEqual(auth.usuario_da_sessao(token), "admin")                                # corrigido: continua valendo (a sessão não foi apagada)

    def test_o_prazo_de_15_dias_continua(self):
        token = auth.criar_sessao("admin")
        with _com_o_relogio_em(14 * DIA):
            self.assertEqual(auth.usuario_da_sessao(token), "admin")
        with _com_o_relogio_em(16 * DIA):
            self.assertIsNone(auth.usuario_da_sessao(token))

    def test_o_proximo_login_apaga_os_logins_do_futuro_de_todo_mundo(self):
        agora = int(time.time())
        hashes = [auth._hash_token(f"login-do-futuro-{i}") for i in range(3)]
        for h, dias, usuario in zip(hashes, (365, 30, 1), ("admin", "operador", "admin")):
            self._sql("INSERT INTO sessoes (token_hash, usuario, criado_em, expira_em) VALUES (?, ?, ?, ?)", h, usuario, agora + dias * DIA, agora + dias * DIA + 7 * DIA)
        marcas = ",".join("?" for _ in hashes)
        self.assertEqual(self._um(f"SELECT COUNT(*) FROM sessoes WHERE token_hash IN ({marcas})", *hashes), 3)
        auth.criar_sessao("operador")
        self.assertEqual(self._um(f"SELECT COUNT(*) FROM sessoes WHERE token_hash IN ({marcas})", *hashes), 0)

    def test_o_login_de_agora_de_outra_pessoa_nao_e_apagado(self):
        outro = auth.criar_sessao("operador")
        auth.criar_sessao("admin")
        self.assertEqual(auth.usuario_da_sessao(outro), "operador")


class TestARotaDoRelogio(BaseComServidor):
    def test_devolve_a_hora_do_servidor_e_a_tolerancia(self):
        antes = int(time.time() * 1000)
        r = self._pedido("GET", "/relogio.json")
        depois = int(time.time() * 1000)
        self.assertEqual(r.status, 200)
        self.assertEqual(r.cabecalhos["content-type"].split(";")[0], "application/json")
        self.assertEqual(r.cabecalhos["cache-control"], "no-store")
        dados = json.loads(r.corpo)
        self.assertEqual(sorted(dados), ["agora", "tolerancia_minutos"])
        self.assertTrue(antes <= dados["agora"] <= depois, dados)
        self.assertEqual(dados["tolerancia_minutos"], 10)

    def test_abre_so_com_login(self):
        r = self._pedido("GET", "/relogio.json", cabecalhos_extras={"Cookie": ""})
        self.assertEqual((r.status, r.caminho), (303, "/login"))


class TestAFaixaNasTelas(BaseComServidor):
    def test_toda_tela_do_sistema_tem_a_faixa_escondida_e_carrega_o_script(self):
        for caminho in ("/", "/clientes", "/locacoes", "/config", "/conta"):
            with self.subTest(caminho=caminho):
                corpo = self._pedido("GET", caminho).corpo
                self.assertRegex(corpo, r'<div id="faixa-relogio"[^>]*data-endereco="/relogio.json"[^>]*\shidden></div>')
                self.assertIn('<script src="/static/js/relogio.js"></script>', corpo)

    def test_a_tela_de_login_nao_tem(self):
        corpo = self._pedido("GET", "/login", cabecalhos_extras={"Cookie": ""}).corpo
        self.assertNotIn("faixa-relogio", corpo)

    def test_a_faixa_usa_o_visual_de_aviso_amarelo_e_o_hidden_vale_mesmo_com_display_flex(self):
        css = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".faixa-relogio[hidden]{display:none;}", css)                             # sem isto o display:flex do .flash mostraria a faixa vazia
        self.assertIn("flash warning faixa-relogio", (RAIZ / "app" / "templates" / "base.html").read_text(encoding="utf-8"))


class TestATolerancia(unittest.TestCase):
    def test_a_tolerancia_mora_num_lugar_so(self):
        self.assertEqual(relogio.TOLERANCIA_DO_RELOGIO_MINUTOS, 10)
        self.assertIs(backup.TOLERANCIA_DO_RELOGIO_MINUTOS, relogio.TOLERANCIA_DO_RELOGIO_MINUTOS)
        donos = [p.name for p in (RAIZ / "app").rglob("*.py") if re.search(r"^TOLERANCIA_DO_RELOGIO_MINUTOS\s*=", p.read_text(encoding="utf-8"), re.M)]
        self.assertEqual(donos, ["relogio.py"])

    def test_o_login_usa_a_mesma_tolerancia(self):
        self.assertEqual(auth._TOLERANCIA_DO_RELOGIO, relogio.TOLERANCIA_DO_RELOGIO_MINUTOS * 60)

    def test_o_aviso_de_backup_do_dashboard_continua_so_de_backup(self):
        """Decisão do dono (20/10): o aviso do Dashboard não foi ampliado para logins do futuro."""
        dashboard = (RAIZ / "app" / "routers" / "dashboard.py").read_text(encoding="utf-8")
        self.assertIn("backups_com_data_do_futuro()", dashboard)
        self.assertNotIn("sessoes", dashboard)


DRIVER = r"""
const fs = require('fs'), vm = require('vm');
const casos = JSON.parse(fs.readFileSync(0, 'utf8'));
const fonte = fs.readFileSync(process.argv[1], 'utf8');
(async () => {
  const saida = [];
  for (const c of casos) {
    const faixa = {hidden: true, textContent: '', dataset: {endereco: c.endereco || '/relogio.json'}};
    const pedidos = [];
    let leituras = 0;
    const fetchFalso = (endereco, opcoes) => {
      pedidos.push([endereco, opcoes]);
      if (c.rejeita) return Promise.reject(new Error('sem rede'));
      if (c.status) return Promise.resolve({ok: false});
      return Promise.resolve({ok: true, json: () => Promise.resolve({agora: c.servidor, tolerancia_minutos: c.tolerancia})});
    };
    const sandbox = {
      document: {getElementById: id => (id === 'faixa-relogio' && !c.semFaixa) ? faixa : null},
      window: c.semFetch ? {} : {fetch: fetchFalso},
      fetch: fetchFalso,
      Date: {now: () => (leituras++ === 0 ? c.navegador : (c.navegadorDepois === undefined ? c.navegador : c.navegadorDepois))},
    };
    vm.runInNewContext(fonte, sandbox);
    await new Promise(r => setTimeout(r, 20));
    saida.push({hidden: faixa.hidden, texto: faixa.textContent, pedidos: pedidos.length, opcoes: pedidos.length ? pedidos[0][1] : null, endereco: pedidos.length ? pedidos[0][0] : null});
  }
  console.log(JSON.stringify(saida));
})();
"""


@unittest.skipUnless(shutil.which("node"), "sem o Node.js não dá para rodar o JavaScript da faixa")
class TestOJavascriptDaFaixa(unittest.TestCase):
    NAVEGADOR = 1_800_000_000_000
    MIN = 60_000

    def _rodar(self, *casos):
        completos = [{"navegador": self.NAVEGADOR, "tolerancia": 10, **c} for c in casos]
        r = subprocess.run(["node", "-e", DRIVER, str(RAIZ / "app" / "static" / "js" / "relogio.js")], input=json.dumps(completos), capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def _servidor(self, minutos):
        return {"servidor": self.NAVEGADOR + int(minutos * self.MIN)}

    def test_ate_a_tolerancia_nao_avisa_e_acima_avisa(self):
        for minutos, avisa in ((0, False), (9, False), (10, False), (-10, False), (10.5, True), (11, True), (-11, True)):
            with self.subTest(minutos=minutos):
                (saida,) = self._rodar(self._servidor(minutos))
                self.assertEqual(saida["hidden"], not avisa, saida)

    def test_a_tolerancia_vem_do_servidor(self):
        (a, b) = self._rodar({**self._servidor(20), "tolerancia": 30}, {**self._servidor(20), "tolerancia": 15})
        self.assertTrue(a["hidden"])
        self.assertFalse(b["hidden"])

    def test_o_texto_diz_quanto_e_para_que_lado(self):
        casos = [(11, "11 minutos", "à frente"), (-11, "11 minutos", "atrás"), (59, "59 minutos", "à frente"), (60, "1 hora", "à frente"), (120, "2 horas", "à frente"),
                 (-180, "3 horas", "atrás"), (47 * 60, "47 horas", "à frente"), (48 * 60, "2 dias", "à frente"), (-3 * 24 * 60, "3 dias", "atrás"),
                 (365 * 24 * 60, "365 dias", "à frente")]
        saidas = self._rodar(*[self._servidor(m) for m, _, _ in casos])
        for (minutos, duracao, lado), saida in zip(casos, saidas):
            with self.subTest(minutos=minutos):
                self.assertFalse(saida["hidden"])
                self.assertIn(f"está {duracao} {lado} do relógio deste computador", saida["texto"])
                self.assertIn("confira a data e a hora do Windows nos dois", saida["texto"])

    def test_a_hora_do_servidor_e_comparada_com_o_meio_do_caminho(self):
        """O pedido leva um tempo: o navegador lê o relógio antes e depois do pedido e compara com o meio. Aqui o pedido "demorou" 4 minutos (o navegador leu N e N + 4 min)."""
        quatro = {"navegadorDepois": self.NAVEGADOR + 4 * self.MIN}
        # servidor em N + 12 min: com o meio (N + 2 min) são 10 minutos (dentro da tolerância); só com o "antes" seriam 12 e só com o "depois" seriam 8
        # servidor em N - 8 min: com o meio (N + 2 min) são 10 minutos (dentro); só com o "depois" (N + 4 min) seriam 12 (fora)
        # servidor em N + 14 min: com o meio são 12 minutos (fora da tolerância), e o texto diz 12
        dentro_1, dentro_2, fora = self._rodar({**self._servidor(12), **quatro}, {**self._servidor(-8), **quatro}, {**self._servidor(14), **quatro})
        self.assertTrue(dentro_1["hidden"], dentro_1)
        self.assertTrue(dentro_2["hidden"], dentro_2)
        self.assertFalse(fora["hidden"], fora)
        self.assertIn("12 minutos", fora["texto"])

    def test_pede_a_hora_sem_cache_e_no_endereco_que_a_faixa_traz(self):
        (saida, outro) = self._rodar(self._servidor(0), {**self._servidor(0), "endereco": "/outro-endereco.json"})
        self.assertEqual(saida["pedidos"], 1)
        self.assertEqual(saida["endereco"], "/relogio.json")
        self.assertEqual(outro["endereco"], "/outro-endereco.json")                             # o endereço vem da faixa (data-endereco), não está escrito no script
        self.assertEqual(saida["opcoes"]["cache"], "no-store")
        self.assertEqual(saida["opcoes"]["credentials"], "same-origin")

    def test_sem_resposta_do_servidor_fica_calada(self):
        for caso in ({"rejeita": True}, {"status": 500}):
            with self.subTest(caso=caso):
                (saida,) = self._rodar(caso)
                self.assertEqual((saida["hidden"], saida["texto"]), (True, ""))

    def test_pagina_sem_a_faixa_ou_navegador_sem_fetch_nao_faz_nada(self):
        saidas = self._rodar({**self._servidor(60), "semFaixa": True}, {**self._servidor(60), "semFetch": True})
        self.assertEqual([s["pedidos"] for s in saidas], [0, 0])
        self.assertEqual([s["hidden"] for s in saidas], [True, True])


if __name__ == "__main__":
    unittest.main()
