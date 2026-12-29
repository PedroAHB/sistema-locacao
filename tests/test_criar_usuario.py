"""Testes: o script offline "Criar Usuario.bat" (tools/criar_usuario.py) — o sistema nasce só com o usuário "admin"; este script cria os outros.

Banco temporário criado do schema, com senhas SÓ DE TESTE inventadas aqui; as respostas que a pessoa digitaria vêm de funções falsas (as mesmas do teste do
Redefinir Senha). Nunca toca o banco real.

- cria o usuário com a senha (só o hash) e ele entra no sistema; anota na tela Atividade;
- recusa nome inválido, nome repetido (sem diferenciar maiúscula) e senha fora das regras da tela Minha conta, sem alterar nada;
- recusa em vez de criar um banco vazio quando o banco não existe; Ctrl+C cancela sem alterar nada;
- o "Criar Usuario.bat" é ASCII puro, usa o .venv e chama o script.

Rodar com:
    python -m unittest tests.test_criar_usuario
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth
import app.database as database
from app.utils import ler_atividade_recente
from tests.test_redefinir_senha import NOVA, RAIZ, _Base, _Falas
from tools import criar_usuario as script


class TestCriarUsuario(_Base):
    def _rodar(self, falas, argv=()):
        return script.principal(list(argv), falas.entrada, falas.ler_senha, falas.saida)

    def _usuarios(self):
        return [r[0] for r in self._sql("SELECT nome_usuario FROM usuarios ORDER BY id")]

    def test_cria_o_usuario_que_ja_pode_entrar(self):
        falas = _Falas(respostas=["  maria.souza "], senhas=[NOVA, NOVA])
        self.assertEqual(self._rodar(falas), 0)
        self.assertEqual(self._usuarios(), ["admin", "operador", "maria.souza"])
        self.assertEqual(auth.autenticar("maria.souza", NOVA)[0], "maria.souza")
        self.assertNotIn(NOVA, self._sql("SELECT senha_hash FROM usuarios WHERE nome_usuario='maria.souza'")[0][0])
        self.assertIn("Usuários que já existem: admin, operador", falas.texto())
        self.assertIn("Pronto. O usuário maria.souza foi criado", falas.texto())

    def test_pela_opcao_nao_pergunta_o_nome(self):
        falas = _Falas(senhas=[NOVA, NOVA])
        self.assertEqual(self._rodar(falas, ["--usuario", "joao"]), 0)
        self.assertNotIn("Nome do usuário novo", falas.texto())
        self.assertIn("joao", self._usuarios())

    def test_nome_invalido_ou_repetido_nao_cria_nada(self):
        for nome in ("", "ab", "maria souza", "joão", "x" * 31, "ADMIN", "Operador"):
            with self.subTest(nome=nome):
                falas = _Falas(respostas=[nome], senhas=[NOVA, NOVA])
                self.assertEqual(self._rodar(falas), 1)
                self.assertIn("Nada foi alterado.", falas.texto())
        self.assertEqual(self._usuarios(), ["admin", "operador"])

    def test_senha_fora_das_regras_tem_tres_chances_e_depois_desiste(self):
        falas = _Falas(respostas=["carla"], senhas=["carla", "curta", NOVA, NOVA + "diferente"])
        self.assertEqual(self._rodar(falas), 1)
        self.assertNotIn("carla", self._usuarios())
        self.assertIn("Nada foi alterado.", falas.texto())

    def test_sem_banco_nao_cria_um_vazio(self):
        database.DB_PATH.unlink()
        falas = _Falas(respostas=["carla"], senhas=[NOVA, NOVA])
        self.assertEqual(self._rodar(falas), 1)
        self.assertFalse(database.DB_PATH.exists())
        self.assertIn("Não encontrei o banco", falas.texto())

    def test_ctrl_c_cancela(self):
        falas = _Falas(respostas=["carla"], senhas=[NOVA])          # a segunda senha não vem: a janela fechou
        self.assertEqual(self._rodar(falas), 1)
        self.assertIn("Cancelado. Nada foi alterado.", falas.texto())
        self.assertNotIn("carla", self._usuarios())

    def test_anota_na_tela_atividade(self):
        self._rodar(_Falas(respostas=["carla"], senhas=[NOVA, NOVA]))
        (linha,) = ler_atividade_recente(database.DATA_DIR / "logs" / "atividade.log")
        self.assertIn("Usuário carla criado pelo Criar Usuario.bat", linha["mensagem"])


class TestArquivoBat(unittest.TestCase):
    def test_usa_o_ambiente_isolado_e_chama_o_script(self):
        texto = (RAIZ / "Ferramentas" / "Criar Usuario.bat").read_bytes().decode("ascii")                 # ASCII puro: o cmd do Windows não lê acento de .bat
        self.assertIn("\r\n", texto)
        self.assertNotIn("\n", texto.replace("\r\n", ""))
        self.assertIn(r'if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"', texto)
        self.assertIn(r'"%PY%" tools\criar_usuario.py', texto)
        self.assertIn("pause", texto)


if __name__ == "__main__":
    unittest.main()
