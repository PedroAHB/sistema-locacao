# Sistema de Gestão — Sistema de Locação

Sistema local de gestão para a empresa, feito para organizar clientes, contratos,
equipamentos, preços e financeiro em um só lugar — no lugar de planilhas soltas.

> Este documento é um manual completo: explica desde **como baixar e abrir o sistema
> pela primeira vez** até **como usar cada tela no dia a dia**. Não é preciso entender
> nada de informática para seguir os passos — mesmo quem nunca instalou um programa no
> computador ou nunca ouviu falar de "GitHub" consegue seguir, um passo de cada vez, na
> ordem em que aparecem.
>
> **Com pressa?** No Windows: instale o [Python](#22-o-que-precisa-estar-instalado-no-computador) marcando "Add python.exe to PATH", baixe o ZIP deste repositório (botão verde **Code**),
> extraia, e na pasta `Ferramentas` dê duplo clique em `Preparar Ambiente.bat` e depois em `Iniciar Sistema de Locacao.bat`. A senha do usuário `admin` aparece **uma única vez** na janela
> preta: anote-a.

## Índice

1. [O que é este sistema](#1-o-que-é-este-sistema)
2. [Instalação (primeira vez)](#2-instalação-primeira-vez)
3. [Uso do dia a dia (abrir o sistema)](#3-uso-do-dia-a-dia-abrir-o-sistema)
4. [Manual de uso — passo a passo de cada função](#4-manual-de-uso--passo-a-passo-de-cada-função)
5. [Usar em mais de um computador (acesso em rede)](#5-usar-em-mais-de-um-computador-acesso-em-rede)
6. [Backup — como proteger os dados](#6-backup--como-proteger-os-dados)
7. [Atualizar o sistema no futuro](#7-atualizar-o-sistema-no-futuro)
8. [Importar dados de uma planilha](#8-importar-dados-de-uma-planilha)
9. [Problemas comuns e o que fazer](#9-problemas-comuns-e-o-que-fazer)
10. [Para quem for mexer no código (parte técnica)](#10-para-quem-for-mexer-no-código-parte-técnica)
11. [Licença](#11-licença)
12. [Política de segurança](#12-política-de-segurança)

---

## 1. O que é este sistema

Muitas locadoras usam planilhas do Excel para controlar clientes, contratos de
equipamentos (cavaletes, roçadeiras, martelos rompedores, etc.), preços e o financeiro.
Esse controle por planilha tem limites: fica difícil buscar informação rápido, não há
alertas automáticos, e é fácil perder o controle de quem devolveu ou não um
equipamento.

Este sistema resolve isso. Ele funciona **no computador da empresa, sem precisar de
internet**, e organiza automaticamente:

- **Clientes** — cadastro, telefone, histórico de tudo que cada um já alugou;
- **Contratos** — o que foi alugado, para quem, quando deve voltar;
- **Devoluções** — controle de quando o equipamento efetivamente voltou;
- **Equipamentos e preços** — a tabela de preços vigente, sempre à mão;
- **Manutenção** — horímetro de cada máquina, revisões preventivas com aviso automático,
  ordens de serviço, custos e histórico completo de cada equipamento;
- **Financeiro** — contas a receber, contas a pagar, quem está devendo;
- **Documentos** — listas prontas para consulta e exportação (CSV, Excel e PDF).

Se a empresa já tem os dados numa planilha, **não é preciso digitar tudo de novo**: o catálogo de equipamentos,
os clientes e as locações antigas entram de uma vez pela tela de importação (veja a seção [8](#8-importar-dados-de-uma-planilha)).

---

## 2. Instalação (primeira vez)

Esta seção é só para o momento em que o sistema é instalado pela primeira vez em um
computador. No dia a dia, depois de instalado, basta um duplo clique (seção 3).

Siga os passos **nesta ordem**: primeiro baixar os arquivos (2.1), depois preparar o
computador para rodá-los (2.2 a 2.4), e por fim abrir o sistema (2.6).

### 2.1. Baixar os arquivos do sistema

Os arquivos do sistema ficam guardados em um site chamado
**GitHub**, abertos para qualquer pessoa (não precisa ter conta) — é de lá que se baixam para instalar em um computador novo. Um arquivo
"ZIP" é como uma caixa que guarda vários arquivos compactados dentro; depois de
baixada, essa caixa precisa ser "extraída" (aberta) antes de usar — os passos abaixo
mostram como.

1. Abra o navegador de internet (Chrome, Edge, etc.) e acesse este endereço:
   **[github.com/PedroAHB/sistema-locacao](https://github.com/PedroAHB/sistema-locacao)**;
2. Vai abrir a página do repositório (a lista de arquivos, com este manual embaixo);
3. Nessa página, clique no botão verde escrito **"Code"** (Código),
   perto do canto superior direito da lista de arquivos;
4. Vai abrir uma pequena caixa — clique em **"Download ZIP"** (Baixar ZIP);
5. Espere o arquivo baixar. Ele normalmente vai para a pasta **Downloads** do
   computador, com um nome parecido com `sistema-locacao-main.zip`;
6. Quando terminar de baixar, encontre esse arquivo (pela pasta Downloads, ou pelo
   aviso de download que aparece no navegador) e clique nele com o **botão direito**
   do mouse;
7. No menu que aparece, escolha **"Extrair Tudo..."** (ou "Extract All...") — esse
   recurso já vem pronto no Windows, não precisa instalar nada a mais;
8. Escolha uma pasta de destino — por exemplo, dentro de **Documentos** — e clique em
   **"Extrair"**;
9. Uma pasta nova vai aparecer, com um nome parecido com `sistema-locacao-main`. **Essa é
   a pasta do sistema**, mencionada em todo o resto deste manual. Se quiser, pode
   renomeá-la para algo mais simples, como `Sistema de Locação` — isso não atrapalha o
   funcionamento.

A partir daqui, todos os passos seguintes acontecem **dentro dessa pasta**.

### 2.2. O que precisa estar instalado no computador

Só uma coisa: o **Python**, que é um programa gratuito que faz o sistema funcionar por
trás das cenas (o usuário nunca vai precisar mexer nele diretamente).

**Como instalar o Python:**

1. Acesse **[python.org/downloads](https://www.python.org/downloads/)** no navegador;
2. Baixe o **Python 3.15** (é a versão com que o sistema foi testado; uma 3.15 mais nova também serve);
3. Abra o arquivo baixado;
4. **Muito importante:** na primeira tela da instalação, marque a caixinha que diz
   **"Add python.exe to PATH"** (ela costuma ficar embaixo, perto do botão de instalar).
   Se pular esse passo, o sistema não vai funcionar depois;
5. Clique em "Install Now" e aguarde terminar;
6. Pronto, pode fechar o instalador.

### 2.3. Onde ficam os arquivos do sistema

Todos os arquivos do sistema ficam na pasta que você extraiu no passo 2.1 — por
exemplo:

```
C:\Users\SeuUsuario\Documents\Sistema de Locação
```

Dentro dela, os arquivos mais importantes para quem só vai usar o sistema são:

- pasta **`Ferramentas`** — reúne todos os arquivos de duplo clique (`.bat`); o principal é o **`Iniciar Sistema de Locacao.bat`**, que abre o sistema (a tabela logo abaixo explica cada um);
- **`README.md`** — este manual;
- pasta **`data`** — é onde ficam guardados todos os dados da empresa (clientes,
  contratos, financeiro). **Nunca apague essa pasta.**

**A pasta `Ferramentas`** guarda os nove arquivos de duplo clique do sistema (todos terminam em `.bat`; é só dar duplo clique, uma janela preta abre e mostra o que está acontecendo):

| Arquivo | Para que serve | Quando usar |
|---|---|---|
| `Iniciar Sistema de Locacao.bat` | Abre o sistema (e o navegador) e, na primeira vez, libera o acesso dos outros computadores da mesma rede. Se o sistema cair, abre de novo sozinho. | Todo dia, para começar a trabalhar (é o que o ícone da Área de Trabalho abre). |
| `Preparar Ambiente.bat` | Instala as peças que o sistema usa, nas versões testadas (precisa de internet). | Uma vez, ao instalar num computador novo, e depois de uma atualização que troque as peças. |
| `Redefinir Senha.bat` | Define uma senha nova para quem esqueceu a de agora. | Só quando alguém esqueceu a senha. |
| `Criar Usuario.bat` | Cria um usuário novo (o sistema nasce só com o `admin`): pede o nome e a senha duas vezes. | Quando outra pessoa da empresa for usar o sistema. |
| `Restaurar Backup.bat` | Troca o banco de dados pelo de um backup: mostra os backups já conferidos, pergunta qual (ou aceita o arquivo do pendrive) e guarda o banco de agora sem apagar. | Num computador novo, ou quando o banco deu problema (seção [6](#como-restaurar-um-backup-recuperar-os-dados)). Feche o sistema antes. |
| `Criar Atalho na Area de Trabalho.bat` | Cria na Área de Trabalho o ícone "Sistema de Locacao" (com a logo), que abre o sistema. | Uma vez, se quiser um ícone na Área de Trabalho. |
| `Iniciar com o Windows.bat` | Faz o sistema abrir sozinho (minimizado) quando alguém entra no Windows. | Opcional; só no computador que fica ligado para os outros usarem. |
| `Nao iniciar com o Windows.bat` | Desfaz o anterior. | Só se quiser desligar o início automático. |
| `Liberar Acesso em Rede.bat` | Abre a porta do sistema no Windows só para os computadores da mesma rede (Wi-Fi ou cabo). **O `Iniciar Sistema de Locacao.bat` já chama este sozinho na primeira vez**, então normalmente você nunca abre este. | Só se você respondeu Não à permissão do Windows e agora quer liberar, ou se os outros computadores deixaram de abrir o endereço. |

### 2.4. Instalando as peças que o sistema usa (feito uma única vez)

As "peças" são programas pequenos que o sistema usa por trás das cenas. Elas ficam numa pasta própria do sistema (chamada `.venv`), separada do resto do
computador, para que nada que seja instalado ou atualizado em outros programas estrague o sistema.

1. Dentro da pasta `Ferramentas` (que fica dentro da pasta do sistema), dê **duplo clique em `Preparar Ambiente.bat`**;
2. Uma janela preta abre e mostra várias linhas passando. Isso é normal: o computador está baixando e instalando as peças nas versões exatas que o sistema foi
   testado (**precisa de internet só agora**). Pode levar alguns minutos;
3. Quando aparecer **"Pronto."**, aperte qualquer tecla para fechar a janela. A partir daí o `Iniciar Sistema de Locacao.bat` usa esse ambiente sozinho.

### 2.5. A primeira abertura: banco novo e o usuário admin

Na primeira vez que o sistema abre, a pasta `data` ainda não tem o arquivo `locacao.db`: o sistema cria um banco de dados **vazio** (sem equipamentos, sem
clientes, sem contratos) e um único usuário, **`admin`**. A senha do `admin` é sorteada e aparece **uma única vez** na janela preta, num quadro como este:

```
============================================================
 Senha inicial gerada para o usuário 'admin':
   (a senha aparece aqui)
 Anote agora — ela não será mostrada de novo.
============================================================
```

**Anote essa senha antes de fechar a janela.** Depois de entrar, troque-a em **Minha conta** (seção [3.4](#34-trocar-a-minha-senha-e-o-que-fazer-se-eu-esquecer)).
Se perder a senha, o `Redefinir Senha.bat` define uma nova. Para quem prefere escolher a senha antes da primeira abertura, a variável de ambiente
`LOCACAO_SENHA_ADMIN` faz o sistema usar a senha dela no lugar da sorteada.

**Outras pessoas da empresa** ganham o seu próprio usuário com o **`Criar Usuario.bat`** (pasta `Ferramentas`, no computador do sistema): ele pede o nome do
usuário novo e a senha duas vezes. Todos os usuários veem e fazem as mesmas coisas no sistema.

**Os dados da empresa** entram de dois jeitos: digitando nas telas (Equipamentos, Clientes, Contratos) ou trazendo de uma planilha do Excel pela tela
**Configurações → Importar planilha** (seção [8](#8-importar-dados-de-uma-planilha)).

Se o sistema está sendo **levado para um computador novo** e já tinha dados no antigo, não comece do zero: **restaure o backup primeiro** com
`Ferramentas\Restaurar Backup.bat` (seção [6](#como-restaurar-um-backup-recuperar-os-dados)), que traz de volta os dados, os usuários e as senhas.

### 2.6. Abrindo o sistema pela primeira vez

1. Dentro da pasta `Ferramentas` (dentro da pasta do sistema), dê **duplo clique em `Iniciar Sistema de Locacao.bat`**;
2. Uma janela preta ("janela de comando") abre — é o sistema "ligando". **Ela precisa
   ficar aberta** o tempo todo em que o sistema estiver em uso (pode minimizá-la, só
   não feche);
3. Em poucos segundos, o **navegador de internet padrão do computador** (Chrome,
   Edge, etc.) abre sozinho, já na tela de entrada do sistema. Entre com o usuário
   `admin` e a senha anotada (seção [2.5](#25-a-primeira-abertura-banco-novo-e-o-usuário-admin)); abre a
   tela inicial (Dashboard);
4. **Se o Windows perguntar algo sobre "Firewall" ou "acesso à rede":** clique em
   **"Permitir acesso"**. Isso só faz o sistema conseguir ser usado por outros
   computadores da empresa (veja a seção [5](#5-usar-em-mais-de-um-computador-acesso-em-rede));
   não tem relação com internet nem deixa o sistema visível para fora da empresa.

### 2.7. Como saber se está tudo funcionando

Se a aba do navegador abriu sozinha e, depois de entrar, aparece a tela inicial
(Dashboard) com números como "clientes ativos" e "contratos no total" (no começo, zero),
está tudo certo.

### 2.8. Se der algum erro na instalação

| O que aparece | O que fazer |
|---|---|
| A página do GitHub diz "404 — Page not found" ao tentar baixar (passo 2.1) | O endereço foi digitado errado: confira letra por letra, é github.com/PedroAHB/sistema-locacao |
| A janela preta fecha sozinha muito rápido, e o navegador nunca abre | Repita o passo 2.4 (instalar as peças) — provavelmente esse passo não foi feito ainda |
| Mensagem citando a palavra `python` como "não reconhecido" | O Python não foi instalado com a opção "Add python.exe to PATH" marcada — desinstale o Python e instale de novo, marcando essa opção |
| O navegador abre mas mostra "não é possível acessar este site" | A janela preta pode ter fechado, ou o sistema ainda está terminando de abrir — espere alguns segundos e atualize a página (F5). Se persistir, confira se a janela preta ainda está aberta |
| Abre uma tela com "Erro interno" ou algo em inglês estranho | Feche a janela preta, espere 10 segundos e dê duplo clique em `Iniciar Sistema de Locacao.bat` de novo. Se persistir, veja a seção [9](#9-problemas-comuns-e-o-que-fazer) |

---

## 3. Uso do dia a dia (abrir o sistema)

### 3.1. Criando um atalho na Área de Trabalho (recomendado, faça uma vez só)

Para não precisar abrir a pasta do sistema toda vez, dê duplo clique em
**`Criar Atalho na Area de Trabalho.bat`** (fica na pasta `Ferramentas`). Isso cria
um ícone chamado **"Sistema de Locacao"**, já com a logo do sistema, direto na Área de
Trabalho — só precisa fazer isso uma vez. Dali em diante, é só dar duplo clique nesse
ícone para abrir o sistema, sem precisar procurar a pasta.

### 3.2. Abrindo o sistema no dia a dia

No dia a dia, depois de instalado (e do atalho criado, seção 3.1), usar o sistema é
simples:

1. Dê duplo clique no atalho **"Sistema de Locacao"** na Área de Trabalho (ou em
   **`Iniciar Sistema de Locacao.bat`**, dentro da pasta `Ferramentas`, se preferir);
2. Uma janela preta abre, e logo em seguida o navegador abre sozinho na tela do
   sistema (poucos segundos);
3. Entre com o seu usuário e a sua senha e use normalmente, como qualquer site. O login **continua
   valendo depois que o sistema é fechado e aberto de novo** (ou o computador é reiniciado): você só
   precisa entrar outra vez depois de 15 dias ou se clicar em **"Sair"** (no menu lateral). (Se o relógio do computador estiver
   adiantado quando você entra e depois for corrigido, esse login deixa de valer e o sistema pede a senha de novo uma vez: assim ele nunca vale mais que os 15 dias.) Quando o login vence com uma tela aberta e você clica em algum link, o sistema pede a senha e, **depois de entrar, abre a tela que você estava abrindo** (com a busca e o filtro que ela tinha), e não o Dashboard; vale também para quem estava mandando um formulário (volta para a tela do formulário; o que foi digitado nele não é guardado). O sistema só volta para telas dele mesmo, nunca para o endereço de outro site. Para trocar a sua senha, use **"Minha conta"** (seção [3.4](#34-trocar-a-minha-senha-e-o-que-fazer-se-eu-esquecer));
4. Para encerrar o sistema de verdade, feche a **janela preta** (pode minimizá-la
   enquanto usa o sistema, só não feche).

**Atenção:** fechar só a aba do navegador não desliga o sistema — ele continua rodando
na janela preta (e, se outros computadores estiverem acessando pela rede, continua
funcionando para eles). Para reabrir a tela em uma aba nova sem reiniciar nada, basta
digitar o endereço mostrado na janela preta no navegador de novo. Para desligar de
verdade, feche a janela preta.

Não é preciso salvar manualmente — cada informação é gravada assim que confirmada
(por exemplo, ao clicar em "Salvar" ou "Gerar contrato").

**Se o sistema parar sozinho** (um erro inesperado, por exemplo), a janela preta mostra "O sistema parou… Abrindo de novo em 5 segundos" e ele volta sozinho,
sem ninguém precisar fazer nada (o motivo fica guardado, seção [9](#9-problemas-comuns-e-o-que-fazer)). Fechar a janela, ou apertar Ctrl+C nela, continua sendo o
jeito de encerrar de propósito. Se o sistema já estiver aberto e alguém der duplo clique no atalho de novo, ele só abre o navegador na tela do sistema que já está
rodando (não sobe um segundo).

### 3.3. Abrir sozinho quando o computador ligar (opcional)

Para o sistema ficar disponível para os outros computadores da empresa sem ninguém precisar abri-lo depois de ligar ou reiniciar este computador, dê duplo clique em
**`Iniciar com o Windows.bat`** (uma vez só). Dali em diante, sempre que alguém entrar no Windows neste computador, o sistema abre sozinho, **minimizado** (o
navegador não abre sozinho: use o ícone da Área de Trabalho para abrir a tela). Para desfazer, dê duplo clique em **`Nao iniciar com o Windows.bat`**.

### 3.4. Trocar a minha senha (e o que fazer se eu esquecer)

**Trocar a senha (quem sabe a de agora):**

1. No menu lateral, embaixo, clique em **"Minha conta"**;
2. Digite a **senha atual**, a **nova senha** e a nova senha de novo (para conferir) e clique em **"Trocar senha"**;
3. A nova senha precisa ter **pelo menos 8 caracteres** e não pode ser o seu nome de usuário, igual à de agora, nem uma das mais fáceis de adivinhar (`12345678`, `senha123`,
   `locacao`…). Uma frase curta, com letras e números, é uma boa senha. Quem já sabe a de agora é o único que consegue trocar por essa tela.

Ao trocar, **você continua dentro**, mas a mesma conta é **encerrada em todos os outros computadores e navegadores** onde estava aberta: neles será preciso entrar de novo com a
senha nova. Errar a senha atual 5 vezes seguidas bloqueia a conta por alguns instantes (o mesmo bloqueio do login).

**Esqueci a senha (não sei a de agora):** isso se resolve no **computador onde o sistema fica**, por quem cuida dele:

1. Dentro da pasta `Ferramentas` (dentro da pasta do sistema), dê duplo clique em **`Redefinir Senha.bat`** (funciona com o sistema aberto ou fechado);
2. Digite o **número ou o nome** do usuário, depois a **senha nova** duas vezes. A senha **não aparece** na tela enquanto é digitada, é normal;
3. Quando aparecer **"Pronto"**, a senha daquele usuário já é a nova, e quem estava com essa conta aberta em qualquer lugar foi desconectado. Entre com a senha nova.

Cada troca, e cada tentativa de troca com a senha atual errada, fica anotada em **Configurações → Atividade**. A senha nunca é guardada nem mostrada em texto, só um código irreversível
(hash) dela.

---

## 4. Manual de uso — passo a passo de cada função

**As palavras do sistema.** Cada palavra tem um único sentido em todas as telas:

| Palavra | O que é |
|---|---|
| **Contrato** | O aluguel de equipamentos para um cliente (menu **Contratos** = a lista; **Novo contrato** = criar um). |
| **Relatório** | Dentro de um contrato: o registro de uma remessa, devolução, troca ou assistência técnica. |
| **Documentos** | Menu com as listas para consulta e para exportar em **CSV, Excel ou PDF** (clientes, contratos por período, inadimplência, equipamentos em campo, devoluções vencidas, vendas de acessórios, contas a pagar vencidas...) e o **Resumo de Locação**, o histórico de um cliente em um documento do **Word** ou **PDF**, com prévia na tela. |
| **Fila de revisão** | Cadastros e contratos migrados da planilha que precisam de conferência manual (menu, Dashboard e ficha do contrato/cliente). |
| **Caixa** | As entradas e saídas de dinheiro (dentro de **Contas e caixa**, no Financeiro). |
| **Movimentação** | Só o que mexe em **equipamento** (quanto saiu, voltou ou foi trocado num relatório). |

### 4.1. Dashboard (tela inicial)

Ao abrir o sistema, a primeira tela mostra um resumo geral da empresa: quantos clientes ativos
existem, quanto há **a receber** (o saldo pendente das contas a receber) e quanto disso já está
**vencido** (clique no cartão para ver as contas em atraso no Financeiro), quantos contratos estão
abertos, quais estão **pendentes de devolução**, quantos
equipamentos estão disponíveis, o resumo da manutenção, os cartões do mês e os rankings de
equipamentos mais alugados (por número de contratos: um contrato conta uma vez por equipamento, mesmo com remessa ou troca do mesmo equipamento) e de clientes.
O total de contratos, quantos foram lançados no sistema e os clientes ativos ficam no alto do quadro **Contratos por mês**.

**Hoje e amanhã.** Logo abaixo dos números do topo fica o quadro **Hoje e amanhã**, com o que pede ação: as **Entregas** (contratos que começam hoje ou amanhã, com a hora, o cliente, a obra e os itens), as **Retiradas** (contratos que terminam hoje ou amanhã e ainda têm equipamento com o cliente) e as **Contas que vencem hoje** (pelo saldo, com o botão **Registrar pagamento**). Ao lado de cada contrato, uma etiqueta diz **Entregar na obra** ou **Cliente vem buscar** (nas entregas) e **Recolher na obra** ou **Cliente devolve na loja** (nas retiradas), conforme o campo **Entrega ou cliente retira?** do contrato (veja 4.4); sem esse campo preenchido, não há etiqueta. Quem está com o **prazo vencido** não se repete aqui: aparece só na caixa **Contratos pendentes de devolução**, logo abaixo (o contrato que vence hoje fica nas retiradas e, depois que passa a hora combinada, entra também nessa caixa). Quem já devolveu tudo não aparece nas retiradas. Só entram contratos feitos no sistema (os migrados da planilha não têm prazo); quando não há nada, o quadro diz isso. O dia e a hora vêm do relógio do computador principal.

**Aviso de que o sistema foi encerrado sem aviso.** Se o sistema parou sem avisar (o programa foi fechado à força, o Windows
o encerrou ou ele parou por um erro) e abriu de novo, o Dashboard mostra uma faixa amarela no topo: "O sistema foi reaberto
depois de parar sem aviso", com a hora da última vez que ele respondeu e a hora em que voltou. **Quem estava lançando algo
nesse momento deve conferir se o lançamento foi salvo**: o sistema nunca guarda um lançamento pela metade (ou foi salvo
inteiro, ou não foi salvo), mas o último pode ter se perdido; o que já estava salvo não foi afetado. O botão **"Entendi"**
tira o aviso (o aviso some sozinho depois de 7 dias) e a ocorrência fica registrada em **Atividade**. A faixa só aparece
quando o `Iniciar Sistema de Locacao.bat` reabriu o sistema sozinho, ou quando alguém o abriu de novo em até 15 minutos; **não**
aparece quando você fecha a janela, sai do Windows ou desliga o computador pelo menu Iniciar, nem quando o computador
fica desligado por horas (o sistema não tem como saber se foi de propósito) e nem depois de uma atualização feita como
manda a seção 7.

Contratos que aparecem na caixa **"Contratos pendentes de devolução"** são os que já
passaram do prazo combinado e ainda têm equipamento com o cliente — tanto os que não devolveram
nada (Pendente de devolução) quanto os que devolveram só uma parte (Devolvido parcial; a coluna
Situação diz qual é qual) — é a primeira coisa a olhar todo dia. Cada linha traz o cliente e o endereço da obra, os equipamentos do contrato com as quantidades, quem busca (**Recolher na obra** ou
**Cliente devolve na loja**), os dias de atraso e o botão **Conferir devolução**; no celular e em janela estreita, cada contrato vira um cartão. É a mesma lista do documento
**Devoluções vencidas**, só sem os contratos marcados como não devolvidos: o documento traz esses também, por isso o total dele é maior que o número do cartão. Quando há algum, o Dashboard diz quantos são, na linha abaixo dos cartões ("2 contratos marcados como Não devolvidos: fora da contagem de pendentes de devolução, mas na lista do documento Devoluções vencidas", com o link). Os **dias de atraso** contam
**por data** nas duas telas (e na cobrança): um prazo de ontem às 20 h, visto hoje às 10 h, já é **1 dia**
de atraso; a hora do dia não conta. No **dia do prazo** o contrato já fica "Pendente de devolução" assim que passa
a hora combinada (para dar tempo de ligar para o cliente no mesmo dia) e a coluna Atraso do Dashboard escreve
**"hoje"** (os relatórios e as planilhas mostram 0); a conta a receber só vence no dia seguinte, e devolver ainda no
dia do prazo não cobra dia a mais.

O botão **"Conferir devolução"** de cada linha abre direto o **Novo relatório já em "Devolução total"**, com a
quantidade de cada item preenchida com o que ainda está com o cliente: você só confere o que voltou, ajusta se voltou menos
(ou troque o tipo para Devolução parcial) e salva. Assim ninguém lança uma remessa por esquecer de trocar o tipo, que
no formulário comum (botão "+ Novo relatório" da ficha do contrato) sempre começa em "Remessa".

O número **"equipamentos disponíveis"** (por exemplo, 40/40) conta tipos de equipamento
do catálogo, não peças. Alugar peças **não** diminui esse número: um cavalete ou um
compactador alugado continua contando como disponível, porque a empresa tem mais peças
dele. O equipamento só sai da contagem quando você cadastrou as unidades dele com
**número de patrimônio** (tela do equipamento, em **Unidades individuais**) e **todas** essas
unidades estão alugadas ou paradas em manutenção — ou quando ele está marcado como
indisponível ou parado por uma ordem de serviço. Ao devolver uma unidade, ela volta a contar na hora.
As peças de um contrato marcado como **Não devolvido** continuam contando como **em uso** (e a unidade com
patrimônio continua ocupada): elas não voltaram, então não aparecem como disponíveis na lista de Equipamentos nem
na tela de novo contrato, exatamente como no documento **Equipamentos em campo**. Quando a devolução for lançada no contrato,
elas voltam a contar como livres.

### 4.2. Cadastrar um cliente novo

1. No menu à esquerda, clique em **Clientes**;
2. Clique no botão cinza claro **"+ Novo cliente"**;
3. Preencha o nome, o **tipo** (pessoa física ou jurídica), o **CPF/CNPJ** e o **endereço** (os quatro são obrigatórios e trazem a palavra "obrigatório" ao lado do nome do campo) e,
   se tiver, o telefone, o CEP, a cidade e o resto;
4. Clique em **Salvar**.

**Os dados obrigatórios.** Um cliente **novo** só é cadastrado com o tipo (pessoa física ou jurídica; "não informado" não vale), o CPF/CNPJ e o endereço: sem um deles o sistema
mostra a frase "Informe o CPF ou o CNPJ do cliente." (ou a do tipo, ou a do endereço) e não grava nada. Na tela **Editar cliente**, quem **já tem** esses dados não consegue apagá-los (nem trocar o tipo
de volta para "não informado"), mas o cliente que veio da planilha antiga **sem** um deles continua podendo ser editado sem ser obrigado a preencher: são muitos (boa parte dos clientes antigos não
têm CPF/CNPJ) e o sistema não trava a correção de um telefone ou de um apelido. Quem quiser completar esses cadastros preenche o que falta; daí em diante o dado não se apaga.

**Apelido ou nome fantasia.** Ao lado do nome (os dois dividem a mesma linha, em duas colunas) há o campo opcional **"Apelido ou nome fantasia"**: é como o cliente é
conhecido ("Dona Maria", "ACME"). A busca de clientes (aqui, no Novo contrato e nos Documentos) também acha por ele, e a ficha
do cliente mostra o valor (com o rótulo "Apelido" para pessoa física e "Nome fantasia" para empresa). Os clientes que vieram
da planilha antiga já trazem o apelido preenchido, e agora ele pode ser corrigido na tela **Editar cliente**. Salvar um
cadastro de uma tela que ainda não tinha o campo nunca apaga o apelido que já estava gravado; só apaga quem esvazia o campo. A explicação do campo fica na dica do ícone **?** ao lado do rótulo (passe o mouse, ou toque nele no celular), como nas outras telas, e não mais escrita dentro do campo.

**CPF/CNPJ com número errado.** O sistema confere a quantidade de números (11 para CPF, 14 para CNPJ) e, se o
documento estiver completo mas com o **dígito final errado**, ele **salva do mesmo jeito** e mostra um aviso
amarelo pedindo para você conferir. O mesmo aviso vale para fornecedores e para o CNPJ dos "Dados da empresa"
(Configurações). O aviso aparece a cada salvamento enquanto o número continuar errado.

**CPF/CNPJ que já está cadastrado.** Assim que você digita o CPF/CNPJ (na tela **Novo cliente** e na **Editar cliente**), o sistema vê se **outro cliente ativo** (ou com restrição, mesmo inativo)
já tem o mesmo número (com ou sem pontos, é o mesmo) e, se tiver, mostra um **aviso amarelo embaixo do campo** com o nome dele e o link **"Abrir esse cadastro"** (abre em outra aba,
para você não perder o que já digitou). Ao clicar em **Salvar**, o sistema ainda pergunta **"Cadastrar mesmo assim?"**: é você quem decide, porque duas pessoas diferentes podem ter o
mesmo número digitado (por engano ou de propósito); respondendo "Cancelar", nada é gravado. Na edição, a pergunta só vem **se você mudou o CPF/CNPJ**: um cliente antigo que já tem
número repetido não pergunta a cada correção de outro campo. O cliente inativo sem restrição e o próprio cadastro não contam; quem tem **restrição (não alugar novamente)** conta sempre, e o aviso diz isso. Depois de salvar, a faixa "Atenção: já existe um cadastro ativo com o mesmo
CPF/CNPJ" continua aparecendo, como segunda proteção.

**Cliente com restrição (não alugar novamente).** A restrição pode vir da planilha importada (coluna Restrição) e é colocada sozinha quando um contrato é encerrado com equipamento ainda com o cliente ou com
pagamento não recebido. Cliente restrito sai da lista de ativos e não aparece na busca da Novo contrato — e o
sistema **confere isso ao gerar o contrato** (veja 4.4). Na tela **Editar cliente** não existe marca de
restrição: para tirar um cliente da lista de ativos à mão, use o botão vermelho **Inativar**, no canto inferior
direito do formulário (o sistema pede a sua confirmação antes).

### 4.3. Localizar um cliente já cadastrado

1. Clique em **Clientes**;
2. Na caixa de busca, digite parte do nome, apelido, CPF/CNPJ ou telefone;
3. Clique em **Buscar** (ou aperte Enter);
4. Clique no nome do cliente para ver a ficha completa — telefones, histórico de
   contratos, valores pendentes.

**A busca do menu (a lupa no alto da barra à esquerda).** Em qualquer tela, digite pelo menos 2 letras e ela procura ao mesmo tempo em clientes, contratos, **relatórios**, equipamentos,
**máquinas**, ordens de manutenção, fornecedores e planos (até 5 de cada tipo); as **setas** andam pelos resultados, **Enter** abre o escolhido (ou o primeiro) e **Esc** fecha. O que dá para digitar: o **nome** ou apelido do cliente; o **CPF/CNPJ** com ou sem
pontos (22233300 acha o CNPJ 11.222.333/0001-81); um pedaço do **telefone**, com ou sem DDD, parênteses e traço (99628 ou (19) 99628), e o resultado mostra o telefone que combinou; o **número
de um relatório** (R008-2) — leva à ficha do relatório e diz o tipo, o contrato e o cliente; e o **número de patrimônio** de uma máquina (BET-01) — leva à ficha da máquina (a ordem de serviço
daquele patrimônio continua aparecendo ao lado). Telefone e documento só entram na busca quando o que você digitou tem **só números** (e sinais de telefone ou documento) e pelo menos 3 dígitos:
uma busca com letra, como "R008-2", nunca traz clientes por causa dos números dela.

**A ficha do cliente responde "o que ele tem e quanto deve".** Logo abaixo dos três quadros do alto (Contato, Financeiro e Contratos) há o quadro **"Com o cliente agora"**: uma
linha para cada equipamento que ainda está com ele, com a **quantidade**, o **contrato** (clique no número para abrir) e o **prazo** — e, se o prazo já passou, o selo vermelho
com os **dias de atraso**. Os mais atrasados vêm primeiro e o alto do quadro diz o total ("34 peças em 2 contratos"). É a mesma conta do documento **Equipamentos em campo**, só dos
contratos daquele cliente: a devolução parcial tira o que voltou, a devolução total tira o contrato e a assistência técnica não tira a máquina. Os **contratos antigos, da planilha,
marcados como "equipamento não devolvido"** aparecem numa lista logo embaixo (o sistema não tem a peça por peça deles); se não houver nada, o quadro diz "Nenhum equipamento com este
cliente agora". Mais abaixo, o **Histórico de contratos** ganhou duas colunas: **Valor** (o mesmo da lista de Contratos) e **Pendente** (o que ainda falta receber daquele contrato,
já descontado o que foi pago; "—" quando não falta nada). Uma conta lançada à parte, sem contrato, não cai em nenhuma linha: uma nota embaixo do histórico diz quanto é, para a
soma da coluna Pendente fechar com o cartão **Financeiro**.

**Quem está inativo.** A lista abre só com os clientes **ativos**. No campo **Filtro** ao lado da busca há também **Todos**
(ativos e inativos juntos), **Revisão pendente**, **Inativos** e **Inativos que devem** (só os inativos que ainda têm conta a
receber pendente). Quando algum cliente inativo ainda deve, a lista de ativos mostra no alto um **aviso amarelo** — por exemplo
"7 clientes inativos ainda devem R$ 15.346,20" — com o link **Ver quem são**, que abre a lista dos **Inativos que devem**. É
essa dívida que faz a soma do Financeiro ser maior que a soma da coluna "Valores a receber" da lista de ativos. Se você digitou uma
busca, o aviso conta só os inativos que combinam com ela; sem nenhum inativo devendo, o aviso não aparece.

### 4.4. Fazer um contrato (alugar um equipamento para um cliente)

1. Clique em **Novo contrato** no menu (ou no botão **"+ Novo contrato"** do Dashboard);
2. No campo **Cliente**, digite o nome e clique no cliente certo quando aparecer na
   lista;
3. Preencha o **Número do contrato** (o número que a empresa usa para identificar
   esse contrato — pode ser sequencial, do jeito que a empresa preferir usar);
4. Preencha a **data/hora de início** e o **término previsto** (quando o equipamento
   deve voltar). Se o início estiver **mais de 1 ano à frente de hoje** (quase sempre é o ano
   digitado errado, como 2062 em vez de 2026), o sistema pergunta "A data está certa?" antes de
   salvar; reservar para a semana ou o mês que vem não pergunta nada;
5. Em **Itens**, escolha o equipamento, a quantidade e o período (diária, semana,
   quinzena ou mês) — o valor é calculado sozinho, a partir da tabela de preços;
6. Clique em **"+ Adicionar item"** se for alugar mais de um equipamento no mesmo
   contrato;
7. Se houver desconto, acréscimo ou frete a cobrar, preencha esses campos — o total é
   recalculado na hora. Esses valores **nunca podem ser negativos** e o **total nunca fica abaixo de
   zero** (um desconto de R$ 5.000,00 num contrato de R$ 300,00 é recusado, com aviso vermelho na
   própria tela). Um **desconto de 30% do valor dos itens ou mais** pede confirmação antes de salvar;
   ao editar um contrato, só pede de novo se o desconto mudou. Na hora de devolver, **o desconto fica limitado ao que o contrato cobra**:
   nenhuma devolução cobra menos que zero. Se a devolução que leva o desconto cobra menos que ele (por exemplo, o 1º item é
   cortesia, ou é barato e voltou cedo), o que não coube abate as outras devoluções do contrato — primeiro as seguintes, depois
   as anteriores — e o cliente tem o desconto combinado inteiro sempre que o contrato cobra o bastante;
8. Clique em **"Gerar contrato"**. O botão e o total ficam sempre à vista, numa barra embaixo da tela.

**O cliente ainda não tem cadastro?** Quando a busca não acha ninguém, aparece **"Cadastrar cliente novo"**, que abre o cadastro em outra aba. O contrato começado fica como está: salve o
cliente, volte à aba do contrato e escolha o nome na lista (a busca é refeita sozinha).

**Entrega ou cliente retira?** Depois do endereço da obra existe o campo **Entrega ou cliente retira?**, com três opções: **Não informado**, **Entregamos na obra** (a loja leva o equipamento e o recolhe; é a opção que já vem marcada num contrato novo) e **Cliente retira na loja**. Ele é opcional e **só serve para o quadro "Hoje e amanhã" do Dashboard** (veja 4.1) separar quem leva e quem busca: **não muda valor, estoque nem prazo**. Dá para trocar a escolha ao editar o contrato.

**Observações do contrato.** No **fim do formulário** (logo acima de "Gerar contrato" / "Salvar alterações") existe o
campo **Observações**, para anotações avulsas da locação (por exemplo: "entregar na portaria B", "cliente paga na
entrega"). É opcional e vale tanto ao gerar quanto ao editar o contrato. O limite é de **500 caracteres** (quebra de
linha conta como 1): a própria caixa não deixa digitar além disso, e o sistema também recusa um texto maior.

**Acessórios (ponteiras, talhadeiras, brocas).** Logo abaixo dos itens existe a seção **Acessórios**
(aparece quando há acessórios cadastrados em Equipamentos). Clique em **"+ Adicionar acessório"**, escolha o
acessório e a quantidade: o valor é **quantidade × preço do cadastro** (o preço é único, não tem diária nem
semana). O valor dos acessórios entra no total do contrato e na conta a receber, é **cobrado uma vez só** (junto
com o frete e o acréscimo, na primeira devolução cobrada **que traz o 1º item do contrato** — mesmo parcial, mesmo sobrando outro
equipamento com o cliente; se esse item nunca voltar por devolução, no relatório que fecha o contrato) e a peça **fica com o cliente**: acessório **não entra
em remessa, devolução nem estoque**, e nunca segura o contrato aberto. Ao editar o contrato, um acessório que
já estava nele **mantém o preço combinado**, mesmo que o preço do cadastro tenha mudado; só uma linha nova usa o
preço de hoje. Na ficha do contrato, os acessórios aparecem numa tabela própria, abaixo dos itens, e na linha
"Acessórios" do resumo de valores.

**Nº de controle (patrimônio).** Se o equipamento tem **unidades cadastradas** (tela do equipamento,
em "Unidades individuais"), o campo vira uma **lista**: escolha a unidade que vai para o cliente. As que
já estão com outro cliente ou paradas em manutenção aparecem apagadas, com o motivo — não dá para
alugar a mesma unidade duas vezes. Cada unidade vai em **uma linha própria** (quantidade 1); para levar
duas roçadeiras, adicione duas linhas. Equipamento sem unidades cadastradas (como cavaletes) continua com
o campo de texto opcional. O sistema confere tudo de novo ao salvar. Na **troca** de um relatório, a
unidade que entra no lugar também é escolhida da lista e passa a constar com o cliente; a que saiu
volta para a frota. (A unidade substituta é considerada devolvida junto com o encerramento do contrato.)

**Cliente com restrição.** Um cliente restrito não aparece na busca. O único caminho é o botão
**"+ Novo contrato (exige autorização)"** da ficha dele: a tela de Novo contrato mostra o aviso com o motivo da
restrição e só segue se você marcar **"Autorizo alugar mesmo assim"** e escrever o **motivo da
exceção**. O sistema recusa o contrato sem isso, mesmo que ele chegue por outro caminho. A exceção
fica registrada no contrato — quem autorizou, quando e por quê — e aparece na tela dele e no arquivo
de registro do sistema. **A mesma autorização é pedida para mandar uma remessa ou aumentar as peças de um contrato** que
esse cliente já tem (cada nova autorização se junta à anterior, sem apagá-la); devolver, trocar, diminuir ou corrigir datas não pede nada. Se um contrato
com pagamento **não recebido** passa para outro cliente, ele também fica com restrição, e a mensagem avisa.

Depois de gerar o contrato, tudo o que acontece com o equipamento (mais peças, devoluções, trocas,
assistência) é lançado na tela do contrato, em **"+ Novo relatório"** (veja 4.6).

### 4.5. Consultar um contrato

1. Clique em **Contratos** no menu;
2. Busque pelo nome do cliente, número do contrato ou número do relatório de
   devolução;
3. Clique em **Abrir** para ver todos os detalhes: itens alugados, saldo de equipamentos
   (quanto está com o cliente), valores, situação do contrato e do pagamento, o histórico de
   relatórios e as manutenções ligadas ao contrato. Se o contrato tem **observações**, elas aparecem num cartão
   "Observações", logo abaixo de Início / Término previsto / Equipamentos com o cliente (sem texto, a tela não mostra o
   cartão). Nos **contratos antigos (da planilha)**, que não abrem na tela de edição, o cartão aparece sempre: clique
   em **Editar** dentro dele, escreva e clique em **Salvar observações** (isso não muda nenhum outro dado do contrato).

Um contrato pode estar em sete situações — as mesmas em todas as telas (lista de Contratos,
Dashboard, ficha do cliente e tela do contrato):

- **Em andamento** (azul) — dentro do prazo combinado;
- **Pendente de devolução** (amarelo) — o prazo já passou e ainda há equipamento com o cliente;
- **Devolvido parcial** (amarelo) — já houve devolução, mas ainda sobra equipamento com o cliente;
- **Devolvido** (verde) — todo o equipamento saiu do cliente (devolvido ou trocado) e o
  contrato se encerrou sozinho;
- **Devolvido danificado** (amarelo) — igual ao Devolvido (todo o equipamento saiu do cliente), mas algum relatório do contrato foi marcado
  com **"Algum equipamento voltou com defeito"** (veja 4.6). Enquanto ainda há peça com o cliente a situação não muda (continua
  Pendente de devolução, Devolvido parcial ou Não devolvido): o contrato só ganha a etiqueta **com defeito** na lista, na tela do contrato (também em
  cada relatório marcado) e na ficha do cliente. Corrigir o relatório e tirar a marca devolve o contrato a "Devolvido";
- **Não devolvido** (vermelho) — o contrato foi encerrado à mão com equipamento ainda com o cliente;
- **Não aplicável** (cinza) — ajuste **manual**, como o do pagamento: use quando alguma informação do contrato se perdeu ou há dúvida sobre ele
  (na tela do contrato, em **Situação → Ajustar à mão → Ajuste manual da situação do contrato**; vale para contrato do sistema e antigo). O contrato sai dos
  **avisos de atraso** (Devoluções vencidas, "Hoje e amanhã" e a lista de pendentes do Dashboard), mas o equipamento que os relatórios mostram
  com o cliente continua em **Equipamentos em campo** e no estoque. Enquanto estiver assim, o botão "Marcar como não devolvido" fica de fora;
  **Automático** volta a calcular a situação pelos prazos e pelos relatórios.

No Dashboard, os cartões do mês trazem o critério no título: **Contratos iniciados em** (pela data de
início), **Término previsto em** (pelo prazo combinado), **Devolvidos em** (pela data real do relatório
de devolução total, no prazo ou depois dele) e **Peças em contratos iniciados em**. A lista "Contratos
pendentes de devolução" mostra só o que está com o prazo vencido e ainda com equipamento na rua (inclusive
quem já devolveu só uma parte).

**Importante:** o prazo vencer sozinho **não encerra** o contrato: ele só se encerra
quando todo o equipamento voltar, e aí o sistema o encerra sozinho.

**Situação do pagamento.** Pago, Parcial e Pendente **não são digitados**: saem sozinhos do total pago
(o "valor pago" dos relatórios do contrato **mais** o que foi recebido em "Registrar pagamento", nas
contas a receber do Financeiro — pode ser só uma parte), então a lista, a tela do contrato e as contas a
receber sempre concordam. Registre cada pagamento em **um lugar só**, no relatório ou no Financeiro, para
não contar duas vezes. Só há três **ajustes manuais**, no quadro de situação do contrato: **Cortesia** (nada a
cobrar), **Não recebido** e **Não aplicável** (use quando há dúvida sobre o pagamento ou alguma informação do contrato se perdeu; o contrato sai do
faturamento e do ranking do Dashboard). Voltar a "Automático" faz o sistema recalcular pelos
pagamentos. Contratos antigos, vindos da planilha, continuam com a situação que já tinham.

### 4.6. Lançar um relatório (remessa, devolução, troca, assistência)

Tudo o que acontece com o equipamento depois que o contrato começa vira um **relatório** do
contrato. Um contrato pode ter quantos relatórios precisar:

1. Abra o contrato (4.5) e, no alto da tela, clique em **"+ Novo relatório"**. Se o cliente está devolvendo o que levou, use **"Registrar devolução"**, ao lado: é a mesma tela, já em
   Devolução total e com as quantidades preenchidas (o botão só aparece enquanto há equipamento com o cliente);
2. Escolha o **Tipo**: **Remessa** (mais equipamento), **Devolução parcial**, **Devolução total**,
   **Troca parcial**, **Troca total** ou **Assistência técnica**;
3. Digite o **número do relatório**, a data/hora e quem conferiu, e preencha a **quantidade** de cada
   item que foi movimentada — o sistema não deixa devolver mais do que está com o cliente;
4. Se o cliente já pagou algo, preencha o **valor pago** (é ele que faz o pagamento do contrato ficar
   Parcial ou Pago — veja 4.5) e, ao lado, a **forma de pagamento** (Boleto, Dinheiro, PIX ou TED) e **quem pagou**, como no Financeiro (os
   dois são opcionais). Se o cliente pagou parte de uma forma e parte de outra, abra **"Uma parte foi paga de outra forma?"**: o valor pago
   continua sendo o **total** (por exemplo, R$ 1.000,00 em "Valor pago", Dinheiro em "Forma de pagamento") e ali você diz quanto foi na outra
   forma (R$ 400,00 em PIX); o sistema mostra duas linhas, R$ 600,00 em Dinheiro e R$ 400,00 em PIX, na ficha do relatório e em "Pagamentos e
   devoluções registrados neste contrato". Forma, nome ou parte sem o valor pago são recusados, e a parte tem de ser menor que o total;
5. Se algum equipamento voltou com defeito, marque **"Algum equipamento voltou com defeito (danificado)"** (vale para devolução parcial ou total,
   troca e assistência técnica; a remessa não tem essa caixa) e descreva o defeito em "Condição dos equipamentos". Quando todo o equipamento do
   contrato tiver voltado, o contrato passa a **Devolvido danificado** (veja 4.5);
6. Clique em **"Salvar relatório"**.

**Depois de salvar um relatório que voltou com defeito.** Quando a caixa **"Algum equipamento voltou com defeito"** estava marcada (devolução, troca ou assistência técnica; a remessa não tem
essa caixa), a faixa verde que aparece na ficha do contrato — "Relatório registrado." — traz, na mesma faixa, **"Algum equipamento voltou com defeito. Abrir manutenção:"** com um link para cada
equipamento do relatório (com o número de patrimônio, se o relatório disse qual máquina foi). Clique no nome do equipamento e a **ordem de serviço já abre preenchida e ligada ao contrato e ao
relatório** — é o mesmo botão **"Abrir manutenção"** da ficha do relatório, só que sem os dois cliques a mais. O equipamento que já tem uma ordem aberta a partir daquele relatório não é
oferecido de novo (a faixa fica na tela se você recarregar a página).

**A frase embaixo do Tipo.** Logo abaixo do campo **Tipo** (no Novo relatório e ao corrigir um relatório) há uma frase curta que diz o que aquele tipo faz com o equipamento e com a
cobrança, e ela muda sozinha quando você escolhe outro tipo: **Remessa** — mais equipamento vai para o cliente e não cobra nada agora (a cobrança vem na devolução); **Devolução total** —
cobra pelos dias de uso e o contrato fecha; **Devolução parcial** — cobra agora a parte que voltou e o contrato segue aberto; **Troca parcial** e **Troca total** — a peça sai e outra entra
no lugar, sem cobrar nada agora (os dias de uso entram na conta da devolução); **Assistência técnica** — só registra o conserto, o equipamento continua com o cliente.

**Assistência técnica não tira o equipamento do cliente.** Ela só registra o conserto feito na obra (causa, serviço, peças e resultado):
o equipamento continua com o cliente, o aluguel segue contando e o contrato só fecha com a devolução. Por isso o saldo não muda e a
assistência não gera cobrança.

O **saldo de equipamentos** do contrato (contratado, devolvido, trocado e com o cliente)
se atualiza sozinho, e cada relatório aparece no **Histórico** do contrato, de onde também pode ser
aberto, corrigido ou excluído. **Excluir um relatório que tem valor pago** pergunta primeiro (a pergunta diz o valor e que ele sai do
Caixa), só exclui com a confirmação e deixa a exclusão registrada em **Atividade**, com o nome de quem excluiu; relatório sem pagamento
é excluído como sempre.

**Excluir ou diminuir uma devolução (ou uma troca) põe a peça de volta com o cliente**, e o sistema confere antes se ela ainda está livre. Se a **unidade** (nº de patrimônio) já
está com outro cliente, ele recusa e diz com quem. Se as peças já saíram e a quantidade **passa do estoque**, ou se a peça entrou em **manutenção** depois de voltar, a tela pede a
caixa **"Confirmo que passa do estoque"** e o motivo, e a exceção fica na **Atividade**. Com a peça livre, nada muda.

**O que fica na Atividade (Configurações → Atividade).** Os registros ficam guardados **para sempre**, num arquivo só deles no computador do sistema. Além de **toda exclusão** (contrato, relatório, conta a receber, renovação desfeita, ordem de serviço e custo dela, plano de manutenção, equipamento, unidade, telefone de cliente e lançamento do Caixa) e do cancelamento de contas a receber e a pagar, com o que saiu junto, da **edição do contrato** (cliente, número, datas, desconto, acréscimo, frete e valor), da **edição de contas** a receber e a pagar, do **lançamento novo no Caixa** e da **exceção para alugar a cliente com restrição**, dos contratos marcados como não devolvidos, dos backups, das trocas de senha, de **quem criou, alterou ou inativou cada cadastro** (cliente e telefone dele, fornecedor, equipamento, unidade e dados da empresa: para clientes e fornecedores a linha diz só quais campos mudaram, sem o dado antigo nem o novo; para equipamentos, também o preço e a quantidade de antes e de depois) e do **login** (cada entrada no sistema, cada senha errada e cada bloqueio, com o endereço do aparelho; a senha digitada nunca é escrita, nem o que foi digitado no lugar de um usuário que não existe), a tela guarda (com o nome de quem fez, o número do contrato e "de tal valor para tal valor") os **ajustes manuais do pagamento do contrato** (Cortesia, Não aplicável e Não recebido, e o caminho de volta deles), o **ajuste da situação do contrato** para Não aplicável (e de volta para Automático), **toda mudança de pagamento ou de situação do contrato da planilha antiga** e a **troca do valor pago de um relatório** quando você o corrige e o valor muda. Só entra linha quando alguma coisa mudou de verdade: salvar de novo com o mesmo valor não escreve nada. Cortesia e Não aplicável com pagamento já registrado dizem na linha que o ajuste foi confirmado. A tela tem filtro por **Pessoa** (quem tem acesso ao sistema), por **Período** (hoje, semana, mês ou datas escolhidas, com os dois dias incluídos) e por um **trecho do texto** (número do contrato, nome, valor); os filtros valem juntos, "Limpar filtros" volta ao começo e a tela diz quantas linhas combinam. Aparecem as **200 mais recentes** das que combinam: para ver as mais antigas, escolha um período.

**Data muito à frente de hoje.** A data do relatório (de qualquer tipo, ao lançar e ao corrigir) pode
ser até **30 dias à frente de hoje**: o relatório é gravado e a ficha mostra o aviso amarelo "A data do
relatório ainda não chegou". Mais longe que isso (quase sempre o ano digitado errado, 2028 em vez de
2026), o sistema pergunta "A data está certa?" antes de enviar e **só grava se você responder que sim**;
sem isso, uma devolução datada daqui a 2 anos cobrava 24 meses e encerrava o contrato. Ao corrigir um
relatório, a data que ele já tinha não pergunta de novo.

**Acessórios numa remessa.** Na **Remessa**, abaixo de "+ Adicionar equipamento novo" existe o botão
**"+ Adicionar acessório"** (aparece quando há acessórios cadastrados): escolha o acessório e a quantidade
(o valor é quantidade × preço do cadastro). Funciona como os acessórios do contrato: o valor **entra no
contrato e na conta a receber na hora**, é **cobrado uma vez, junto com o frete e o acréscimo, na primeira devolução cobrada que traz o 1º item do
contrato** (se uma devolução assim já foi lançada, o valor dela sobe e o sistema avisa), e a peça
**fica com o cliente** (não volta em devolução). Uma remessa pode ter **só acessórios**, sem equipamento. A ficha da
remessa mostra "Acessórios entregues nesta remessa", e a ficha do contrato indica de qual remessa veio cada um.
Corrigir a remessa troca só os acessórios dela, e **excluir a remessa leva os acessórios que ela entregou** (o valor do
contrato volta). Se o contrato já tinha uma devolução cobrada, o valor dela sobe com os acessórios e o sistema avisa;
e tirar acessórios não deixa o contrato abaixo do que já foi pago. Só a remessa leva acessórios (os outros tipos de
relatório não).

### 4.7. Devolver o equipamento (o contrato se encerra sozinho)

Não existe botão para "fechar" o contrato: ele se encerra sozinho assim que todo o equipamento sai do
cliente. Para devolver:

1. Abra o contrato (4.5) e clique em **"+ Novo relatório"**. Escolha **Devolução total** (quando nada vai
   sobrar com o cliente) ou **Devolução parcial** (quando só volta uma parte). O sistema só aceita Total se
   nada sobrar com o cliente; se sobrar, ele pede Parcial;
2. Digite o número do relatório, a data/hora e as quantidades devolvidas (veja 4.6). O saldo de
   equipamentos do contrato mostra quanto ainda está com o cliente;
3. Em **valor pago**, digite o que o cliente pagou agora: pode ser uma parte do valor, ou nada (o que
   falta fica **Pendente** na conta a receber, no Financeiro). O valor da devolução é calculado sozinho pelos
   dias reais (veja "Como é cobrada a devolução", abaixo). Para um contrato sem cobrança, use **Cortesia** no
   quadro de situação do contrato;
4. Clique em **"Salvar relatório"**. Quando nada mais sobra com o cliente, o contrato passa a
   **Devolvido** sozinho, a data real de devolução é a do último relatório e as peças e unidades devolvidas
   voltam a contar como livres na hora. Se voltar a haver equipamento com o cliente (uma nova remessa, ou
   um relatório corrigido ou excluído), o contrato reabre sozinho.

Se o equipamento não vai mais voltar, use **"Marcar como não devolvido"** (botão no fim da tela do
contrato, só depois do prazo vencido): o contrato fica **Não devolvido**, o pagamento passa a **Não
recebido**, o equipamento que ficou com o cliente é cobrado pelos dias até a marcação e o cliente é
marcado com restrição.

#### Como é cobrada a devolução

O valor de cada devolução é calculado sozinho pelos **dias em que o equipamento ficou com o
cliente**, contados **pela data**, sem olhar a hora (entregue no dia 20 e devolvido no dia 21, às
8h ou às 23h, é 1 dia; o dia seguinte só conta quando a data seguinte chega; o mínimo é 1 dia). O
período que o cliente contratou não entra na conta: vale o que ele realmente usou. O sistema
sempre escolhe a **opção de menor valor** entre as faixas de preço (diária, semana, quinzena e
mês), assim:

- **Até os dias da faixa, paga a faixa cheia**, sem ratear pelos dias. Um rompedor alugado por
  uma semana e devolvido com 1 dia paga **1 diária** (não a semana dividida por 7). Devolvido com
  4 dias, paga **1 semana** (não 4 diárias);
- **Passando dos dias da faixa, paga as faixas cheias mais os dias que sobrarem**, a preço da
  faixa ÷ dias dela. Um compactador que ficaria 1 semana e ficou 9 dias paga a semana + 2 dias a
  (semana ÷ 7);
- **Vale sempre o menor valor**: uma roçadeira alugada por um mês e devolvida com 20 dias paga o
  mês (mais barato que 1 quinzena + 5 dias a quinzena ÷ 15); 30 cavaletes que ficaram 11 dias pagam
  a quinzena cheia (mais barata que 1 semana + 4 dias a semana ÷ 7).

Nos itens cobrados por peça e dia (cavaletes), a conta é a mesma, com o preço por peça. Os preços
usados são os que estavam no catálogo quando o item entrou no contrato (ou na remessa): mudar o
catálogo depois não muda o que já foi combinado. A tela de cada devolução mostra, item a item,
**como o valor foi calculado** (por exemplo, "1 un.: 9 dias → 1 semana + 2 dias (semana ÷ 7)").

#### Remessa: mais equipamento durante o contrato

Quando o cliente pede mais equipamento depois de o contrato começar, lance um relatório do
tipo **Remessa** (no contrato, **+ Novo relatório**). A remessa **só registra a entrega**: não
cobra nada na hora. A cobrança nasce quando o equipamento é devolvido, pela mesma regra acima,
contando os dias desde a entrega da remessa. Exemplo: 1 roçadeira entregue por 1 diária e
devolvida 7 dias depois paga **1 semana (R$ 250,00)**.

Na devolução, o que sai primeiro é o que veio do contrato original e depois as remessas, da mais
antiga para a mais nova. O que já foi cobrado de cada remessa aparece na tela dela ("Cobrança
desta remessa") e no quadro **Financeiro do contrato**.

#### Cliente que pagou mais do que o contrato passou a valer

Quando o cliente já pagou o contrato (ou boa parte dele) e devolve **todo** o equipamento antes do prazo, o contrato passa a
valer só o que foi usado (o "valor realizado"), e o que ele pagou pode ficar **acima disso**. A diferença não some: a ficha do
contrato mostra, no quadro **Financeiro do contrato**, um aviso amarelo **"Pago a mais: R$ X — devolver ao cliente"**, e a aba
**Contas a receber** do Financeiro mostra "N contratos com pagamento a mais" com a lista deles.

Quando você devolver o dinheiro ao cliente, abra **Registrar devolução do dinheiro** no aviso, confira o valor (já vem tudo o
que foi pago a mais; pode devolver só uma parte), diga quem devolveu e a forma, e confirme. O sistema lança uma **saída no
Caixa** ("Devolução ao cliente — contrato N"), o "valor pago" do contrato passa a ser o que ele vale e o aviso some. **O
pagamento que o cliente fez continua no Caixa como entrada**: o Caixa fica com a entrada e a saída, como o dinheiro de verdade.
A devolução não passa do que foi pago a mais e não é feita duas vezes. Se lançar por engano, corrija ou exclua a saída no **Caixa**
(com o motivo): o aviso volta a aparecer enquanto o dinheiro não tiver sido devolvido. Excluir o contrato apaga do Caixa o
recebimento **e** a devolução dele (e pede a confirmação de sempre).

### 4.8. Editar ou excluir um contrato

Ao abrir um contrato criado pelo sistema (não um migrado da planilha antiga), há
dois botões no topo:

- **Editar** — disponível enquanto o contrato não estiver encerrado. Reabre a
  calculadora com tudo preenchido, para corrigir itens, valores ou datas. Ao editar:
  - o **preço combinado** no contrato é mantido nos itens que você não alterar, mesmo que o
    catálogo tenha mudado depois; só itens novos, ou com equipamento ou período trocado, usam o
    preço do catálogo de hoje. Mudar só a quantidade mantém o preço unitário combinado;
  - a tela mostra o **valor atual do contrato** e a **diferença** ao salvar, e pede confirmação
    se o valor for mudar;
  - mudar a **data de início** recalcula a **cobrança das devoluções já lançadas** (o valor de cada
    devolução depende dessa data). A tela avisa antes de salvar e, depois, a mensagem mostra o valor
    realizado de antes e de depois;
  - itens que já aparecem em **relatórios** (uma remessa, uma devolução, uma troca)
    aparecem como "Somente leitura": dá para corrigir o número de controle, mas a quantidade e o
    período só mudam por um relatório. Eles nunca impedem a edição do resto do contrato (cliente,
    datas, endereço, desconto, frete e os demais itens);
- **Renovar** — estende o contrato sem precisar editar. Escolha o **período** (diária, semana,
  quinzena ou mês) e **quantos** períodos: o sistema calcula o novo término a partir do término
  atual (diária, semana e quinzena somam 1, 7 e 15 dias; o **mês é de calendário**, igual à cobrança
  na devolução: 15/02 + 1 mês = 15/03, e quando o mês seguinte não tem o dia — 31/01 + 1 mês — o
  término vai para o último dia (28/02) e **volta ao dia original** na renovação seguinte, 31/03,
  enquanto as renovações de mês forem seguidas; assim devolver no novo término cobra exatamente o
  que foi contratado), mostra a cobrança e o novo término antes de você confirmar, lança essa cobrança no valor do contrato
  e move o **vencimento da conta a receber** para o novo término. **A cobrança da renovação é o que a devolução
  cobraria a mais até o novo término**, pela mesma regra de "vale o menor valor" (só do que o cliente ainda tem do
  contrato original; as remessas são cobradas na devolução, pelos dias reais): numa roçadeira de mês R$ 430,00 e
  semana R$ 270,00, renovar **1 semana** depois de completar 1 mês cobra os 7 dias a preço do mês (**R$ 100,33**), não a
  semana cheia, porque é isso que a devolução cobraria. Assim o valor do contrato passa a ser exatamente o que será
  cobrado se o cliente devolver no novo término (devolvendo antes ou depois, vale sempre o uso real). A renovação fica
  listada na tela do contrato, e a mais recente pode ser desfeita ("Desfazer"). Depois da
  devolução total, vale o valor calculado pelos dias reais;
- **Excluir** — apaga o contrato. O sistema sempre pede confirmação antes. A **conta a receber** do
  contrato é **cancelada junto** (ela não fica no financeiro como uma dívida sem contrato), e um
  contrato com **pagamento registrado não pode ser excluído** — o pagamento sumiria do caixa. Se o
  pagamento foi lançado por engano, corrija o valor pago no relatório antes; se o contrato foi
  cancelado, marque-o como "Cortesia" ou "Não aplicável" (na Situação do contrato).

Contratos migrados da planilha antiga também podem ser excluídos (por exemplo, para
remover um registro duplicado ou claramente errado), mas o sistema avisa que essa
informação é histórica e não tem edição — só exclusão.

### 4.9. Consultar e editar equipamentos e preços

1. Clique em **Equipamentos** no menu;
2. Os itens de locação aparecem organizados por categoria, com os preços de diária,
   semana, quinzena e mês; mais abaixo, os **acessórios** (ponteiras, talhadeiras, brocas: itens de
   preço único, que entram no contrato em "Acessórios") aparecem com o preço;
3. Para alterar um preço, retirar um equipamento de circulação ou cadastrar um equipamento
   novo, clique em **Editar** (ou em **"+ Novo equipamento"**), altere o que for preciso e
   salve. O preço anterior de um item de locação ou venda fica guardado no histórico
   automaticamente.

**Categoria do equipamento.** O campo Categoria do cadastro (novo e edição) mostra as **categorias que já
existem** para você escolher (clique na setinha do campo ou comece a digitar para filtrar). Escrever uma que
não existe **cria a categoria sozinha**: não há cadastro de categorias à parte, ela passa a existir ao salvar o
equipamento e aparece na lista das próximas vezes. Se o que você escrever for igual a uma categoria que já
existe, só mudando maiúscula, acento ou espaço ("cavaletes", "CAVALETES"), o sistema usa a que já está
cadastrada, para não nascer uma segunda categoria quase igual. A categoria é **obrigatória**: sem ela o
sistema não salva o equipamento.

**Situação dos equipamentos.** A coluna Situação da lista é **calculada**, nunca digitada:

- **Disponível** — nada em uso; **Parcial** — parte em uso ou parada por manutenção e ainda sobra, e o
  texto diz o motivo: "Parcial (em uso)", "Parcial (1 em manutenção)" (que leva às ordens de serviço
  abertas do equipamento) ou "Parcial (em uso, 1 em manutenção)"; **Alugado** — nada sobra (todas as unidades com patrimônio estão alugadas ou, sem unidades
  cadastradas, as peças em uso alcançam a "quantidade total" do cadastro);
- **Em manutenção** / **Aguardando manutenção** — o equipamento todo está parado por ordem de serviço;
- **Indisponível** e **Inativo** são as únicas escolhas manuais (campo Situação do cadastro:
  "Ativo — situação automática", "Indisponível" ou "Inativo"). Equipamentos que estavam marcados como
  "Alugado" ou "Em manutenção" à mão voltam para "Ativo" automaticamente na atualização do sistema.

Para equipamentos com unidades cadastradas, a lista mostra também "N de M unidade(s) alugada(s)".

**Equipamento sem "quantidade total".** Sem a quantidade total (e sem unidades com patrimônio), o sistema não
sabe quantas peças sobram: a lista mostra **"Em uso (n)"** no lugar de "Parcial", o indicador "equipamentos
disponíveis" do Dashboard continua contando o equipamento como disponível (passe o mouse no "?" para ver a regra)
e, numa ordem de serviço, qualquer peça parada bloqueia o equipamento inteiro para contratos novos (a tela da
ordem de serviço avisa isso). Para o sistema controlar o estoque, preencha a **Quantidade total** em
**Editar** do equipamento; o sistema nunca inventa quantidades.

**Campos obrigatórios do equipamento.** No cadastro e na edição, o que tem a marca "obrigatório" precisa ser preenchido:
o **nome**, a **categoria** e, no equipamento de **locação**, o **tipo de precificação** (que começa em "Escolha como
cobrar..." e precisa ser escolhido: pacote fechado por período ou taxa por peça e por dia) e os **quatro preços**
(diária, semana, quinzena e mês, lado a lado na mesma linha). Se faltar algum preço, o sistema recusa e diz quais
faltam. O **acessório** (preço único) não tem tipo de precificação nem os quatro preços: nele são obrigatórios a
categoria e o **preço dele**.

**Equipamento em cortesia.** Preencha os quatro preços com **0** e o equipamento passa a ser de **cortesia**: ele
não é cobrado e só entra nos contratos para controlar a **quantidade** (as peças contam como "em uso" e voltam
na devolução como qualquer outro equipamento, só que a cobrança é R$ 0,00). Na lista de Equipamentos aparece
"Cortesia — não cobrado" no lugar dos preços, e na tela do contrato e na Remessa o nome vem com "(cortesia)". Os quatro
precisam ser todos preço ou todos 0: misturar (por exemplo só a diária em 0) é recusado, para um período de graça
não ficar por engano. Em branco também não vale: 0 é uma escolha, não um campo esquecido. Um contrato que tenha só
equipamentos em cortesia (sem frete, acréscimo nem acessório) fica com valor R$ 0,00 e **já aparece como Pago**: a conta
a receber dele, de R$ 0,00, nasce quitada e não fica "Pendente" nem "Vencida" no Financeiro. Se o contrato ganhar
depois um item cobrado, frete ou acessório, a conta passa a valer e é cobrada normalmente. Na ficha do contrato, a
devolução só de peças em cortesia aparece como "R$ 0,00 — cortesia" (remessa, troca e assistência continuam com "—",
porque não têm valor).

**Contrato que chega a R$ 0,00 por decisão sua também fica Pago.** Acontece com um **desconto de 100%** (o sistema só deixa
passar com a confirmação) e com uma **devolução cobrada R$ 0,00 à mão** (valor manual 0) num contrato que tinha valor:
não há nada a receber, então a conta de R$ 0,00 fica paga, o contrato aparece como Pago e nada fica "Vencido" no Financeiro
sem como pagar. Já o contrato de item **cobrado que não tem preço para o período escolhido** (por exemplo, só o preço do mês
e o contrato em diárias) continua **Pendente** de propósito, para alguém notar e corrigir o preço. Em qualquer caso, a
etiqueta e o filtro **Vencido** do Financeiro só contam conta com **saldo a receber**: é o mesmo número do card "a receber
vencido" do Dashboard e da Inadimplência.

**Preços ao cadastrar ou editar.** Se os preços não seguirem a ordem esperada (pacote fechado: diária,
semana, quinzena e mês sempre subindo; taxa por peça e por dia: sempre descendo), o sistema **salva e mostra
um aviso amarelo** para você conferir se não foi engano. Acessório não tem quantidade total (não há controle de
estoque dele).

### 4.10. Usar o financeiro

Em **Contas e caixa**:

- **Contas a receber** — lance o que um cliente deve pagar, com vencimento, e registre os
  pagamentos (parciais ou totais) conforme acontecem: **"Registrar pagamento"** já vem com o que falta,
  mas o valor pode ser editado para o cliente pagar só uma parte — a conta fica **Parcial** e o contrato
  também, na lista de Contratos. A tela de pagamento (a de contas a pagar também) mostra os **pagamentos
  já registrados** naquela conta. **Se o sistema deu erro ou ficou sem responder quando você registrou um
  pagamento, confira essa lista antes de lançar de novo**: se o pagamento já aparece, ele foi registrado e não deve
  ser repetido. Se você abrir a tela de pagamento, o envio ficar sem resposta e você mandar de novo **com a tela de
  antes**, o sistema recusa (aviso amarelo, nada é gravado de novo) em vez de pagar duas vezes; o contrato mostra a
  mesma lista em "Pagamentos e devoluções registrados neste contrato", e a devolução de dinheiro ao cliente tem a mesma
  proteção. Cada contrato ganha **uma conta automática**, criada e atualizada
  sozinha (ela é sempre o que ainda não foi separado em outras contas).
  **Mais de uma conta para o mesmo contrato:** abra "+ Nova conta a receber" e escolha o **Contrato** (ou,
  na tela do contrato, clique em "Lançar outra conta a receber deste contrato"): o valor da nova conta
  sai da conta automática, então o "a receber" do contrato continua igual ao valor dele, só dividido —
  por exemplo R$ 100,00 agora e R$ 220,00 depois. Também dá para **diminuir o valor** da conta
  automática em "Editar": ela passa a valer o que você digitar e o restante vira uma nova conta. Uma
  conta lançada assim pode ser editada (o valor só sobe até o que o contrato ainda não tem em conta
  própria) e cancelada, se ainda não recebeu nada — o valor volta para a automática. Se o valor do
  contrato mudar (uma devolução, uma renovação), só a conta automática acompanha. Contrato marcado como
  Cortesia, Não aplicável ou Não recebido não recebe conta nem pagamento por aqui;
- **Contas a pagar** — mesma lógica, para pagamentos a fornecedores. Os custos de **peças e serviços
  externos** de uma ordem de serviço da manutenção (4.13) também entram aqui, sozinhos, quando você
  marca "Gerar conta a pagar" ao lançar o custo — a conta traz o número da OS e o pagamento é
  registrado aqui;
- **Caixa** — o fluxo de caixa: mostra as entradas e saídas lançadas à mão **e**, sozinhos,
  os pagamentos registrados nos relatórios dos contratos (como entrada, na data do relatório).
  Assim "entradas, desde o começo" e "saldo desde o começo" (os dois cartões do alto do Financeiro, que somam tudo desde o primeiro lançamento)
  sempre incluem tudo o que foi recebido. **Período e totais:** na aba Caixa, o filtro **Período (data do lançamento)** mostra só o que caiu em **Hoje**, **Esta semana**, **Este mês** ou num
  **Período personalizado** (De/Até, os dois dias entram; vale para todas as páginas da lista), e o quadro **Resumo do caixa** logo abaixo soma **entradas, saídas e saldo** de **Hoje**,
  de **Este mês** e do **período da lista** (ou "Tudo, desde o começo", quando não há filtro). Hoje e Este mês não mudam com o filtro; o total do período é o da lista inteira, não só da
  página que está na tela. Só o dia do lançamento conta (a hora de um pagamento não tira o último dia do período).

As três listas aparecem **40 linhas por página** (botões **← anterior** e **próxima →** no rodapé, só quando há mais
de uma página). Os números do topo (a receber, a pagar, entradas e saldo), a busca, o período, a situação e a
ordem das colunas valem para a lista **inteira**, não só para a página; clicar no título de uma coluna volta para a
primeira página. O caixa mostra **todos** os lançamentos, do mais recente para o mais antigo (antes parava nos 200
últimos).

Os números de **"a receber (saldo pendente)"** e **"a pagar (saldo pendente)"** somam o **saldo** de cada conta
(o valor menos o que já foi pago) — o mesmo número aparece no Dashboard, no Financeiro e na coluna
"Valores a receber" da lista de clientes. Contas de contratos marcados como cortesia ou "não
aplicável" não entram.

### 4.11. Cobrar quem está devendo e consultar o faturamento

**Cabeçalho da empresa.** No topo de cada tela de relatório (Clientes, Contratos por período, Equipamentos mais
alugados, Inadimplência e os dois faturamentos) aparece uma linha com o **nome, o CNPJ, o endereço e o telefone**
da empresa, como estão em **Configurações → Dados da empresa** (campo em branco fica de fora). O Excel e o PDF
levam o mesmo cabeçalho; o CSV continua exatamente como era, sem ele (para não atrapalhar a planilha).

Tudo isso fica em **Documentos** (menu), com os botões **"Exportar CSV"**, **"Exportar Excel"** e **"Exportar PDF"**:

**Exportar (CSV, Excel e PDF).** O arquivo sempre leva o relatório **inteiro** (não só a página que está na tela) e o
**mesmo período** escolhido em De/Até, e o nome já vem com a data (por exemplo `clientes_2026-10-08.pdf`):
- **CSV** — a planilha simples de sempre (abre no Excel).
- **Excel (.xlsx)** — planilha de verdade: valores em R$ e datas são números e datas (dá para somar, filtrar e
  ordenar), com a empresa, o relatório, o período e a hora de geração nas primeiras linhas, títulos que ficam parados
  ao rolar, filtro em cada coluna, largura ajustada e pronta para imprimir **na horizontal**. Texto digitado (um nome
  que começa com "=", por exemplo) fica sempre como texto, nunca vira conta.
- **PDF** — folha A4 **na horizontal**, para caber todas as colunas: cabeçalho com os dados da empresa em toda página,
  títulos repetidos a cada página, total no fim, "Gerado em ... por ..." e "Página x de y"; texto comprido quebra de
  linha em vez de sair da página, e o WhatsApp da Inadimplência continua clicável (de um cliente com
  mais de 10 números, saem os 10 primeiros e “e mais N”).

Cada exportação fica registrada na tela **Atividade** (quem, quando, qual relatório, em que formato e quantas linhas;
o conteúdo do relatório não é guardado). Se o Excel ou o PDF não puder ser gerado por falta da peça no computador, a
tela avisa e o CSV continua funcionando (rode o `Preparar Ambiente.bat`, passo 2.4). Um relatório com milhares de
linhas leva alguns segundos para ficar pronto (milhares de contratos dão um PDF de centenas de páginas em
cerca de 5 segundos).

**Resumo de Locação (documento em Word ou PDF).** Em **Documentos → Resumo de Locação** você monta o histórico de um cliente em um documento: um arquivo `.docx`, que abre no Word (e no LibreOffice), ou um PDF:
1. **Busque o cliente**: comece a digitar o nome, o apelido ou o CPF/CNPJ e os clientes que combinam aparecem logo abaixo do campo, com quantos contratos cada um tem (os inativos vêm marcados). Use as setas e o Enter, ou clique no nome; Esc fecha a lista. Não liga para acento nem maiúscula. O botão **Buscar cliente** mostra a lista completa.
2. **Marque os contratos** que entram; o período (De e Até) estreita a lista de um cliente com muitos contratos. Dentro de cada contrato feito no sistema aparecem os **relatórios** dele
   (remessa, devolução, troca...): marcar o contrato marca os relatórios, e dá para desmarcar um a um. Os **relatórios antigos da planilha** (como "Relatórios 91389/91521") são documentos
   soltos e ficam num grupo à parte. O campo **Buscar neste cliente** esconde as linhas que não combinam: procura o **número do contrato**, a **data** (01/09/2026 ou 2026-09-01), o **endereço** da obra, o **CEP** (com ou sem ponto e traço), o equipamento, a situação, o pagamento, o valor e o número dos relatórios; várias palavras se somam e não ligam para acento nem maiúscula. O que a busca esconde continua marcado e entra no documento (a contagem avisa quantos); **Marcar todos** marca só o que está à mostra e **Limpar** desmarca tudo. Marcar todos nunca mexe na opção "Documento para o cliente".
3. **Ver prévia** mostra na própria tela o documento como ele vai sair, sem baixar nada (os três formatos saem dos mesmos elementos, então dizem sempre a mesma coisa). Mexer na escolha depois avisa que a prévia ficou velha; **Atualizar prévia** a refaz. A prévia não fica registrada na Atividade.
4. **Gerar documento Word** ou **Gerar documento em PDF** baixa o arquivo (por exemplo `resumo_de_locacao_construtora_exemplo_2026-11-02.pdf`).

O documento (A4 em pé) traz, nesta ordem:
- o **cliente** (documento, endereço e até 3 telefones; os outros viram "(+N)"), a **posição** (data e hora em que foi gerado, porque o pendente muda todo dia) e um **número de referência**, como `RL-1669-202611021430` (o cliente e o minuto), que também fica registrado na Atividade;
- o quadro **Em números**: contratos e relatórios, período, devolução em atraso e, havendo contrato do sistema, o valor, o pago e o pendente. Os registros antigos com pagamento por fazer (pendente, parcial ou não recebido) ganham uma faixa própria, e, havendo contrato em atraso, uma nota diz quanto o pendente seria com o equipamento devolvido hoje;
- o **Histórico anterior ao sistema**: os contratos e relatórios da planilha antiga numa tabela só, uma linha cada, com a obra embaixo. Eles não têm valor registrado, então entram só datas e equipamentos e ficam fora da soma em reais; o pagamento por fazer sai em negrito;
- cada **contrato do sistema**, em ordem de data: datas, entrega, obra, equipamentos com quantidade, período, preço e valor contratado, acessórios e a **conta do contrato** linha a linha (itens, − desconto, + acréscimo, + frete, + acessórios, + renovações e + remessas já cobradas, até o valor combinado), depois o valor, o pago e o pendente, e os relatórios marcados: remessa (cobrada na devolução), devolução, troca (com o motivo e os patrimônios) e assistência técnica (causa, serviço, peças e resultado). O valor de relatório combinado à mão vem marcado. Contrato com o prazo vencido e equipamento fora ganha **"DEVOLUÇÃO EM ATRASO: N dias"** (ou "o prazo venceu hoje") e, abaixo do quadro de valores, **"Se o equipamento voltar hoje"** com o valor e o pendente de hoje: a devolução é cobrada pelos dias de verdade, então o valor costuma ficar "a mais que o combinado, pelos dias de atraso"; fica "a menos que o combinado" quando parte do equipamento voltou antes do prazo ou está na assistência técnica (que não entra nesta conta) — é a mesma conta da prévia do relatório de devolução; o "Não devolvido" explica a cobrança; o dinheiro devolvido ao cliente e o pago a mais aparecem embaixo; e, se algum relatório do contrato ficou de fora, uma nota avisa que o valor do contrato inclui todos;
- no fim, o **Resumo geral**: uma linha por contrato com a descrição, o valor, o pago e o pendente, a **soma** de todos e a soma de cada equipamento.

Marque **"Documento para o cliente"** na tela para o documento terminar com a frase informativa (o resumo não substitui os contratos) e o campo de ciência (data e assinatura); desmarcada, ele sai sem isso (uso interno). Os números são os mesmos da ficha do contrato. O PDF (A4 em pé, letra Helvetica) usa só o alfabeto do Windows: o sinal de menos e a seta saem como "-" e "->" e um caractere de fora dele, como um emoji no nome do cliente, vira "?"; sem a biblioteca do PDF neste computador só o PDF avisa e o Word continua (rode o `Preparar Ambiente.bat`). As observações do contrato, a condição dos equipamentos, o responsável pelo recebimento e a restrição do cliente nunca vão para o documento. O limite é de 500 contratos por documento (use o período para dividir). Cada documento baixado, em Word ou em PDF, fica registrado na tela **Atividade** (quem, quando, o cliente, quantos contratos e relatórios, a referência e o nome do arquivo; o conteúdo não é guardado).

**Clientes** — todos os clientes (ativos e inativos), com **filtro de Situação** (Todos / Ativos / Inativos) e de
**Restrição** (Todos / Só com restrição / Sem restrição), que valem também no CSV, no Excel e no PDF. Traz nome,
tipo, CPF/CNPJ, cidade, situação, restrição e o **motivo** dela, os **telefones**, a data do **último contrato** e
quantos contratos o cliente tem. Sem filtro, a lista abre com todos. A caixa **Buscar** procura em **todas as
colunas** de uma vez: nome, apelido, tipo (PF/PJ), CPF/CNPJ (com ou sem pontos e traço), cidade, situação ("ativo" não
acha "inativo"), restrição ("sim" ou "não"), o motivo, os telefones (com ou sem parênteses e traço), a data do último
contrato (20/07/2025 ou 2025-07) e a quantidade de contratos. A busca não liga para maiúscula nem acento (zelia acha
Zélia) e várias palavras se somam: "silva locacao" acha quem tem as duas, cada uma onde estiver. Ela soma com os
filtros de Situação e Restrição e vale também na paginação e nos arquivos exportados (o arquivo mostra "Busca: ..." no
título).

**Inadimplência** — quem cobrar hoje. Lista as contas a receber já **vencidas**, pelo **saldo** que falta
(não pelo valor cheio) e pelo **vencimento atual** da conta — renovar ou mudar o prazo do contrato move o
vencimento, e a conta deixa de aparecer como vencida. Cada linha traz o **cliente** (clique para abrir a
ficha), o **contrato**, o **telefone** e o **WhatsApp** (clique em "Abrir conversa"; só celulares com DDD têm
o link, telefone fixo não), o vencimento e os dias em atraso, com o total no rodapé. Um contrato dividido em
mais de uma conta aparece uma linha por conta vencida. A tela mostra **40 contas por página** (o total do rodapé e
o número de contas são sempre os da lista inteira). Logo abaixo vem a seção **"Contratos antigos com pagamento em
aberto"**: os contratos da planilha antiga marcados como **Não recebido**, **Pendente** ou **Parcial**, os mais
recentes primeiro, com cliente, contrato, data, situação, telefone e WhatsApp. Eles **não têm valor registrado**,
então a seção não tem total em R$. A tela mostra os 100 primeiros; os arquivos trazem todos (no Excel é a segunda
aba; no PDF, a segunda tabela; no CSV, as mesmas linhas no mesmo arquivo, com a coluna **Origem** dizendo se a linha é
"Conta a receber" ou "Contrato antigo").

**Faturamento por mês** — responde "quanto faturei em agosto?". **Faturado** é o que foi cobrado nas
devoluções do mês (pela **data da devolução**, seguindo os dias reais e os preços combinados: um contrato
de agosto devolvido em setembro entra em setembro); contratos em cortesia ou "não aplicável" ficam de fora,
e os contratos antigos da planilha não têm valor. **Recebido no caixa** são as entradas do mês, de qualquer
origem. Dá para filtrar por período (De/Até).

**Faturamento por equipamento** — quanto cada equipamento rendeu no período (contratos, peças devolvidas,
valor e % do total), com o valor **só dele**. O que o contrato soma por cima das máquinas aparece em linhas à parte:
cada **acessório** na sua linha (categoria "Acessórios"), **"Frete, acréscimos e descontos dos contratos"**,
**"Dias das peças trocadas por outro equipamento"** (a troca por outro equipamento cobra os dias da peça que saiu junto
com a primeira cobrança da que entrou: esse custo é da peça que saiu, não do substituto) e
**"Ajustes de valor digitados à mão"** (a diferença entre o valor que alguém digitou numa devolução e o que o sistema
calculou, para mais ou para menos). A soma de todas as linhas é o mesmo total do faturamento por mês.

Quando um contrato é renovado ou tem o término alterado, o vencimento da conta dele acompanha, e
ele deixa de aparecer como vencido.

O documento **"Contratos por período"** mostra as mesmas informações da lista de Contratos — número do
contrato, situação (Em andamento, Devolvido, Não devolvido...), pagamento e o valor realizado — e os
**arquivos exportados trazem exatamente o que aparece na tela** (o contrato antigo da planilha, que não tem valor,
sai com o valor em branco e uma nota explicando). Além do período (De/Até), dá para filtrar por **cliente** (parte do
nome, do apelido ou do CPF/CNPJ), por **situação do contrato** e por **pagamento**, com as mesmas opções da lista de
Contratos. No alto aparecem os **totais do filtro inteiro** (não só da página): quantos contratos, o valor total
(somando só os que têm valor, com o aviso de quantos estão **sem valor registrado**) e quantos há em cada situação
(Em andamento, Pendente de devolução, Devolvido...). O Excel e o PDF trazem também a tabela **"Resumo por situação do
contrato"** e a linha de total.

**Equipamentos em campo agora** — o que está com clientes neste momento, nos contratos feitos no sistema (em
andamento, com o prazo vencido, com devolução parcial ou marcados como não devolvidos): primeiro o **resumo por
equipamento** (peças em campo e em quantos contratos), depois **cada contrato** (cliente, situação, equipamento, quantas
peças com o cliente, data de saída, prazo previsto e dias em campo, a saída mais antiga primeiro). A **saída** é o dia em
que saiu a peça mais antiga que ainda está com o cliente: o do contrato ou o da remessa que a levou, e os dias em campo
contam dela. O detalhe por contrato aparece **40 linhas por página** (o total de peças do rodapé é o da lista
inteira; o CSV, o Excel e o PDF trazem todas). No fim, a seção **"Contratos antigos não devolvidos"**: os
contratos da planilha marcados como equipamento não devolvido, com os itens como estavam escritos (a planilha não
controlava peça por peça). Hoje só essa seção tem linhas, porque todos os contratos já cadastrados são antigos.

**Devoluções vencidas** — os contratos do sistema com o **prazo vencido** e equipamento ainda com o cliente (inclusive
os que já devolveram só uma parte e os marcados como não devolvidos, mostrando o que falta voltar), uma linha por contrato, os mais atrasados primeiro,
com telefone e WhatsApp, prazo, dias de atraso e a situação. Também termina com a seção dos contratos antigos não
devolvidos.

**Vendas de acessórios** — os itens de preço único (broca, ponteira...) que entraram em contratos e remessas, pela data
em que foram entregues ao cliente (a do contrato ou a da remessa), com filtro De/Até: o **resumo por acessório**
(quantidade e valor) e a **lista das vendas** (data, cliente, contrato, acessório, quantidade, valor unitário, total e
a **cobrança**: "Cobrado" quando o valor do acessório já entrou numa devolução cobrada do contrato — ele sai uma vez só, junto
com o frete, na devolução que leva o 1º item, mesmo que tenha sido entregue depois dela —, "A cobrar" quando ainda não, "Sem
cobrança" nos contratos em cortesia).

**Contas a pagar vencidas** — o que está atrasado com fornecedores, **pelo saldo** (o valor menos o que já foi pago),
com fornecedor, descrição, categoria, vencimento, dias em atraso, valor, já pago e saldo, as mais atrasadas primeiro e
com o total; logo abaixo, a seção **"A vencer nos próximos 7 dias"**. No CSV, as duas listas vêm juntas, com uma coluna
**Situação** ("Vencida há N dia(s)" / "Vence em N dia(s)").

**Quando a lista está vazia**, o relatório diz o motivo e o que fazer, em vez de só "Nenhum registro encontrado". Por
exemplo, no faturamento: "Ainda não há devoluções cobradas no sistema. O faturamento nasce na devolução dos
equipamentos dos contratos feitos aqui; os contratos antigos da planilha não têm valor e não entram nesta conta." A
mesma frase vai no Excel e no PDF. **Seções e arquivos:** quando um relatório tem mais de uma tabela (ex.: o resumo e o
detalhe), o Excel ganha uma aba por tabela, o PDF as traz uma depois da outra com o título de cada uma, e o CSV, que só
comporta uma tabela, leva a principal (a de detalhe), com a coluna **Origem** ou **Situação** quando mistura linhas de
tipos diferentes.

### 4.12. Fila de revisão

Na importação de uma planilha, alguns registros podem ficar marcados para conferência manual (por exemplo, um cliente sem CPF/CNPJ com grafias diferentes de nome, um contrato sem
data, ou um item de locação que o sistema não conseguiu ligar a um equipamento do catálogo). **Fila de revisão** (menu Sistema) lista esses casos. No alto aparece quantos itens estão
abertos e em quantas **fichas** (clientes e contratos): um mesmo contrato pode ter mais de um problema, e cada linha avisa **"Também nesta ficha"** quando é o caso.

**Por onde começar.** O topo é uma lista curta: os motivos aparecem em três grupos lado a lado, **uma linha por motivo** com o número de itens e o botão **Ver estes**. A explicação do que o motivo
quer dizer e do que fazer fica no ícone **"?"** ao lado do nome (passe o mouse, ou toque) e aparece inteira quando você abre o motivo. Os grupos são **Dados que faltam** (a planilha antiga não trouxe:
contrato sem data, sem número, item não ligado ao catálogo...), **Dados que parecem errados** (ano da data fora do padrão, tipo PF/PJ trocado, nome muito longo) e **Possíveis repetidos** (cadastros
ou contratos que podem ser o mesmo). O botão **Começar** leva ao primeiro motivo; na tela de cada motivo, **Próximo: ...** leva ao seguinte, e quando os itens do motivo acabam a tela diz que acabou e
oferece o próximo. Os botões **Cliente / Contrato / Item de contrato** continuam separando por tipo. **Buscar na fila** acha por nome do cliente, número
do contrato, texto do item ou do detalhe, sem diferença de acento nem de maiúscula (José = jose). Os itens saem **na ordem do guia** (o que mais convém fazer primeiro), **40 por página**, e cada
linha diz **quem ou qual é**: o nome do cliente, o número do contrato (com o cliente) ou a descrição do item (com o contrato e o cliente), todos com link para abrir a ficha. Em celular cada
linha vira um cartão.

**Filtrar por ano e mudar a ordem.** A caixa **"Filtrar por ano ou mudar a ordem"** (fica fechada até você abrir, e já vem aberta quando há filtro em uso) tem **Contratos de (ano)**, **até (ano)**
e **Ordenar por**. Os anos da lista são os dos contratos que têm item aberto (com a contagem); **contrato sem data e cadastro de cliente não têm ano**, então ficam de fora de qualquer filtro por
ano. A ordem vale **dentro de cada motivo** (os motivos seguem a ordem do guia): **mais recentes primeiro**, **mais antigos primeiro** ou **cliente de A a Z**; sem escolher, os cadastros repetidos
que têm **telefone em comum** vêm primeiro (são os mais prováveis de serem a mesma pessoa) e, no resto, o mais novo.

**Histórico antigo.** Quando há um ano no filtro aparece o quadro **"Histórico antigo"**: para os contratos muito antigos que não valem mais o esforço de conferir, **"Deixar os N itens como estão"**
tira todos da fila de uma vez. Só funciona com um ano no filtro (nunca a fila inteira), com a caixinha de confirmação marcada e com o número de itens que você viu na tela (se mudou, nada é marcado).
Nenhum dado é corrigido: cada item fica com a decisão **"Histórico antigo: deixado como está"** (aba Resolvidos, dá para reabrir) e a Atividade registra quem fez, quantos eram e de que anos.

**Corrigir na própria linha.** Para os contratos da planilha antiga, a correção é feita ali mesmo, sem abrir a ficha: **Contrato sem data** e **Ano do contrato destoa** pedem a data
(**Salvar a data**), **Contrato sem número** pede o número (**Salvar o número**), e **Item não mapeado** / **descrição inválida** pedem o equipamento do catálogo (comece a digitar o nome e escolha
na lista; **Ligar ao equipamento**). A pendência composta **"Contrato migrado com pendência"** mostra cada parte em palavras simples (e o que veio da planilha), com o campo de cada uma. O
sistema confere tudo antes de gravar (data que existe, não futura, de 1990 em diante; número de até 40 caracteres; equipamento que existe no catálogo). Contrato feito no sistema não é corrigido
por aqui: a linha manda abrir a ficha.

**Sugestão de equipamento.** Ao lado de cada item sem equipamento o sistema mostra **"Parece ser ..."** com o equipamento do catálogo mais parecido com o texto (e **bem parecido** ou **parecido**),
e o botão **Aceitar**. O sistema só sugere: **nunca liga sozinho**. Quando os números não batem ("Guincho manual de 2 toneladas" contra "Guincho 1 Tonelada") aparece **"Confira os números"** e o botão
pede confirmação. A decisão fica escrita no item: **"Ligado ao equipamento ..."**.

**Quando o item não é do catálogo.** Há três saídas, e cada uma deixa a decisão escrita no item (aba Resolvidos) e na Atividade: **Cadastrar como equipamento novo** (abre o cadastro de equipamento com
o nome já preenchido; ao salvar, o item passa a usar o equipamento novo e sai da fila), **É acessório** (acessório ou peça solta, sem controle de estoque) e **Texto sem sentido** (nome de pessoa,
sinal solto: não é um material). Nas duas últimas o item continua sem equipamento. Dá para marcar vários itens da página e usar **Marcar como acessório** ou **Marcar como texto sem sentido** de
uma vez.

**Mesmo texto.** Na tela do motivo **Item não mapeado ao catálogo** aparece o quadro **"Mesmo texto"**: os textos da planilha que aparecem em mais de um contrato ("Suportes" 17 vezes, no banco
real), **escritos igual ou de jeitos parecidos** ("Platafoas metálicas", "Plataforas metálicas" e "Plateformas metálicas" viram um grupo só, com as grafias listadas). Para o grupo todo você pode
**Aceitar** a sugestão, escolher o equipamento e clicar em **Ligar os N itens** (uma decisão no lugar de N), **Cadastrar como equipamento novo**, ou marcar **É acessório** / **Texto sem sentido**
para todos. Só entram textos com letras e em contratos da planilha; textos com números diferentes nunca se juntam; com mais de 1.000 textos diferentes, só os 1.000 que mais se repetem
são comparados com os parecidos, e os outros se juntam só quando são iguais; se a lista mudou desde que você abriu a tela, nada é feito. Fica na
**Atividade**, com quem fez, o texto e o que foi decidido. **Cada grupo é uma linha só**: à vista fica a melhor sugestão com o botão **Aceitar** (ou, quando não há sugestão, o campo para escolher
o equipamento), e o resto (outras sugestões, o campo do equipamento, **Cadastrar como equipamento novo**, **É acessório**, **Texto sem sentido**) fica no botão **Mais opções**. Os itens da lista
de baixo que **já estão num grupo** ficam **recolhidos** (um aviso diz quantos; **Mostrar também** os traz de volta, e marcar todas só marca as linhas que se veem).

**O lugar depois de cada ação.** Depois de resolver, corrigir, aceitar, decidir, reabrir ou usar o lote, a tela volta na **linha seguinte**, na mesma altura da janela e **destacada**, em vez de
voltar ao topo; se a ação foi recusada (um erro), a tela fica na mesma linha. O lugar é guardado só no navegador e só vale logo depois da ação. Clicar numa linha a põe em foco.

**Atalhos do teclado** (fora dos campos de texto, sem Ctrl, Alt ou Cmd; a dica fica no **"?"** ao lado da barra de progresso): **j** e **k** descem e sobem de linha, **x** marca a linha, **a**
aceita a sugestão, **r** marca como resolvido, **/** vai para a busca, **n** vai para o próximo motivo e **?** mostra a dica. Como a tela volta na linha seguinte, dá para limpar uma lista só com
**a** e **r**. Marcar como resolvido se desfaz em **Resolvidos → Reabrir**.

**Barra de progresso.** No alto da Fila: **"N de M itens já resolvidos (P%) · hoje: H"**. O percentual arredonda para baixo (só chega a 100% com a fila vazia, e aí a tela diz que a fila está
vazia). "Hoje" conta o que foi resolvido hoje por qualquer caminho (a Fila, a ficha do contrato, uma união de cadastros).

**A fila se limpa sozinha.** Corrigir o dado tira da fila tudo o que dependia dele, venha a correção da Fila ou da ficha do contrato: a data resolve "Contrato sem data", "Ano do contrato destoa"
e a parte da data da pendência composta; o número resolve "Contrato sem número" e a parte do número; o equipamento resolve os dois motivos do item. Quando o último item de um contrato (ou de um
cliente) sai da fila, o selo de **"revisão pendente"** dele sai das listas.

**Repetidos lado a lado.** Em **Possível cliente duplicado**, **Documento da planilha já é de outro cadastro** e **Possível contrato repetido**, a linha traz uma tabela comparando os cadastros
(documento, telefone, cidade, quantos contratos, se está inativo) ou os contratos (data, cliente, itens). O botão de resolver diz a decisão ("São pessoas diferentes", "Não são repetidos"). Nos
cadastros de clientes a linha mostra também as **pistas**: **telefone em comum** (o mesmo número com e sem o 9 a mais conta como o mesmo), **mesmo CPF/CNPJ** e **CPF/CNPJ parecidos (erro de
digitação?)**.

**Unir cadastros.** Se for a mesma pessoa, use **"Manter este e unir o outro"** no cadastro que deve ficar. A tela de conferência mostra o que fica, o que é unido a ele e o que muda: os
**contratos**, as **contas a receber** e os **telefones** do outro passam para o que fica (telefone que ele já tem não se repete), o que estava em branco é preenchido com o que o outro tinha (o que já
estava preenchido não é trocado), a **restrição** ("não alugar mais") do cadastro que sai passa para o que fica, e o cadastro unido fica **inativo, com uma nota nas observações** (**nada é apagado**).
Só une com a caixinha de confirmação marcada e se os cadastros não mudaram desde que você abriu a conferência; com mais de um cadastro, é tudo ou nada. **Documentos:** dois CPFs (ou dois CNPJs)
bem diferentes são pessoas diferentes e a união é recusada; CPF de um lado e CNPJ do outro é a mesma pessoa e o CNPJ vira o documento; documentos **parecidos** (até 3 dígitos diferentes, como um erro de
digitação) só unem depois de você **escolher qual está certo** (a tela marca o que passa na conferência dos dígitos verificadores, só como pista; o outro fica anotado nas observações). **Desfazer:**
na aba **Resolvidos** (quadro "Uniões de cadastros que ainda podem ser desfeitas") ou na ficha do cadastro unido, **Desfazer a união** devolve contratos, contas, telefones e campos ao que eram (o que
já foi passado a outro cliente ou editado depois fica como está) e reabre os itens da fila. A **restrição** só sai se nada mais a pede: quem tem contrato **não recebido**, ou ainda tem outro cadastro
restrito unido a ele, continua com ela, e a mensagem diz quem ficou restrito. Cada união e cada desfazer ficam na **Atividade**.

**Resolver sem corrigir.** **Marcar como resolvido** (ou a decisão do guia) tira o item da fila sem mudar nenhum dado: significa "revisei e está como deve ficar". Na tela de um motivo há ainda
**"Marcar os N itens como resolvidos"**, para quando você já conferiu o motivo inteiro: só funciona com a caixinha de confirmação marcada e vale para todos os itens do motivo (também os das outras
páginas); se a lista mudou desde que você abriu a tela, nada é marcado. Cada uso fica na **Atividade**. As caixinhas de marcar valem só para a página aberta.

**Desfazer: a aba Resolvidos.** Cada item resolvido guarda **quando** e **por quem** (quando ele sai porque o dado foi corrigido pela ficha, aparece "pela correção do dado"; os que já estavam
resolvidos antes desta versão aparecem "sem registro de quando"), e o que foi **decidido**, quando houve decisão ("Ligado ao equipamento ...", "É acessório (sem controle de estoque)", "Texto sem
sentido", "Histórico antigo: deixado como está", "Unido ao cadastro ..."). O botão **Resolvidos (N)** abre a lista, do mais recente para o mais antigo, com a busca e os filtros. **Reabrir** (ou
**Reabrir selecionados**) devolve o item à fila e devolve o selo de revisão ao contrato ou ao cliente; fica na **Atividade**. Reabrir **não desfaz uma correção de dado**: a data, o número ou o
equipamento continuam como foram salvos.

Depois de qualquer ação a tela volta para o mesmo motivo, a mesma busca e a mesma página, com o aviso em cima.

Isso é apenas uma lista de apoio — nada foi perdido da planilha importada; o texto original de cada registro continua sempre visível na ficha correspondente.

### 4.13. Manutenção dos equipamentos

O menu **Manutenção** reúne tudo o que diz respeito ao estado da frota. Ele funciona em
cima dos equipamentos que já estão cadastrados — não existe um cadastro separado.

**Painel (Manutenção → primeira tela)**: mostra quantos equipamentos estão em manutenção,
aguardando manutenção, com revisão vencida ou próxima, manutenções programadas, liberados
recentemente e ordens de serviço abertas. Logo abaixo, a lista **"Manutenções que exigem
atenção"** mostra o que precisa ser feito primeiro. O mesmo resumo aparece no Dashboard,
e o número ao lado de "Manutenção" no menu mostra quantas revisões pedem atenção.

**Horímetro** (para máquinas com medidor de horas, como rompedores e geradores):
1. Em **Equipamentos → Editar**, cadastre a máquina em "Unidades individuais" (número de
   patrimônio) e, na linha dela, clique em **Editar** e marque **"Controlar horímetro
   desta unidade"**;
2. Clique no número do patrimônio para abrir a tela da unidade. Ali, em **Leituras do
   horímetro**, informe a leitura, a data e quem leu, e clique em **Registrar leitura**.
   O histórico de todas as leituras fica listado logo abaixo;
3. O sistema mostra sozinho quantas horas a máquina trabalhou desde a última manutenção.
   O horímetro só sobe: uma leitura menor que a última é recusada (quase sempre é erro de
   digitação).

**Sem horímetro: dias em campo** (para o equipamento que não tem medidor de horas, como
roçadeiras e cavaletes com patrimônio): o sistema conta sozinho, pelos contratos, **quantos dias
cada unidade ficou com clientes** — da data de início do contrato (ou da remessa) até a data da
devolução, troca ou assistência, contados pela data (entregue dia 10 e devolvida dia 15 = 5
dias). A tela da unidade mostra o **Uso em campo**: o total e os dias desde a última manutenção
concluída. É a base de uso no lugar do horímetro; contratos migrados da planilha não entram,
porque não têm devoluções registradas. A unidade entregue como substituta numa troca conta da
data da troca até ser trocada de novo ou o contrato ser encerrado.

**Planos de manutenção preventiva** (na tela da unidade, ou em Manutenção → Planos
preventivos):
1. Clique em **"+ Novo plano preventivo"**, dê um nome (ex.: "Troca de óleo") e escolha a
   regra: **a cada X horas**, **a cada X dias em campo** (para quem não tem horímetro), **a
   cada X meses**, **numa data específica** — ou uma combinação (vale a que chegar primeiro).
   A regra por dias em campo precisa de uma unidade (patrimônio);
2. Informe o horímetro/data da última manutenção feita (ex.: óleo trocado com 1.000 h); os
   meses e os dias em campo passam a contar a partir dessa data;
3. O plano passa a mostrar sozinho a situação: **Em dia**, **Próxima** (ex.: "Faltam 5
   horas para a manutenção"), **Vencida**, **Em andamento** (já existe uma ordem de serviço
   aberta para ele) ou **Concluída** (plano de data única já cumprido);
4. Quando chegar a hora, use **"Abrir OS"** ao lado do plano. Ao concluir a ordem de serviço,
   o plano recomeça a contar a partir daquele horímetro e daquela data.

**Ordens de serviço (OS)**:
1. Em **Manutenção → + Nova ordem de serviço**, escolha o equipamento (e a unidade, se ele
   tiver patrimônios cadastrados), o tipo — **Corretiva** (um problema que aconteceu),
   **Preventiva** ou **Inspeção** — e descreva o problema;
2. A OS passa pelas situações **Aberta → Em análise → Em manutenção → Aguardando peça →
   Concluída** (use os botões "Mover para…" na tela da OS; também dá para cancelar);
3. Se o serviço é externo, escolha o **fornecedor / oficina** na lista — ela vem do cadastro de
   **Fornecedores** (cadastre lá quem ainda não existir). Registre os **custos** (mão de obra, peças,
   serviços externos, transporte, outros) e as peças utilizadas. Nos custos de **peças** e **serviços
   externos**, a opção **"Gerar conta a pagar no Financeiro"** já vem marcada: informe o fornecedor e
   o vencimento e a conta aparece em Financeiro → Contas a pagar, ligada à OS (a tela da OS mostra se
   ela está pendente, vencida ou paga). Um custo cuja conta já recebeu pagamento não pode ser
   removido;
4. Para encerrar, clique em **"Concluir e liberar o equipamento"** e informe o serviço
   realizado. O sistema não deixa concluir sem isso.

**Disponibilidade**: enquanto uma OS estiver em análise, em manutenção ou aguardando peça —
ou "aberta" e sem data futura marcada — o equipamento ou a unidade fica **indisponível para
novos contratos**: a tela de Novo contrato, as remessas/trocas dos relatórios e a edição do contrato (no que
aumentou ou mudou de unidade) recusam o item com uma
mensagem clara; o que já estava com o cliente continua editável. Uma preventiva ou inspeção **agendada para uma data futura** não bloqueia até
o dia chegar. Ao concluir ou cancelar a OS, o equipamento volta a ficar disponível sozinho.
Na lista de Equipamentos, a situação passa a mostrar "Em manutenção" ou "Aguardando
manutenção".

**A partir de um contrato**: na tela de um relatório de devolução, troca ou assistência, a
coluna **Manutenção** oferece **"Enviar para inspeção"** e **"Abrir manutenção"** para cada
equipamento que voltou (a unidade já vem escolhida quando o patrimônio foi informado). Na tela
do contrato, há **"Abrir manutenção"** ao lado de cada item. A OS guarda o caminho **Cliente
→ Contrato → Relatório → Equipamento → Problema → Manutenção → Solução**, e o contrato e o
relatório passam a listar as manutenções ligadas a eles. Se uma inspeção encontrar defeito,
o botão **"Precisa de manutenção"** abre a OS corretiva a partir dela — e o equipamento só
volta a ficar disponível quando todas as OS dele forem concluídas.

**Histórico e custos**: ao abrir um equipamento (Equipamentos → Editar) ou uma unidade, a
seção **Histórico de manutenção** mostra, em ordem cronológica, todas as ordens de serviço
(problema, causa, serviço realizado, peças, custo, horímetro), inspeções e leituras de
horímetro, além do custo total de manutenção já acumulado por equipamento e por unidade.

**Indicadores** (Manutenção → Indicadores): manutenções e custo por equipamento, equipamentos
que mais dão problema, maior custo de manutenção, tempo médio em manutenção, horas
trabalhadas entre manutenções e o que está vencido ou perto da revisão — filtrável por
período (3, 6, 12 meses ou tudo). O cartão **"a pagar de manutenção"** mostra quanto das
contas a pagar de peças e serviços da manutenção ainda está pendente (e quanto já venceu), com
atalho para o **Financeiro** (já filtrado) e para o cadastro de **Fornecedores**: o dinheiro da
manutenção é sempre pago e conferido lá, nunca dentro da OS. No Financeiro, a busca de contas
a pagar também procura pela categoria (digite "Manutenção").

### 4.14. Imprimir uma tela

Qualquer tela do sistema pode ser impressa (ou salva em PDF) com **Ctrl + P**, no próprio
navegador. Não existe um botão "Imprimir" no sistema.

No papel, a tela sai assim:

- **Folha A4 em pé**, em **preto no branco** (mesmo que o sistema esteja no tema escuro). As
  etiquetas de situação (Devolvido, Pendente…) saem só com a borda, sem cor.
- **Sem o menu, os botões, os filtros e os formulários de lançamento rápido**: só o conteúdo
  da tela. Nas telas com abas, sai só a aba que está aberta.
- **No topo**, o nome, o endereço e o telefone da empresa (os de **Configurações → Dados da
  empresa**, os mesmos usados nos documentos), sem logotipo.
- **As tabelas são reduzidas para caber na largura da folha**, e o cabeçalho delas se repete em
  cada página. Se uma lista ficar apertada, escolha **Horizontal** na janela de impressão.

Isto vale para consultar e arquivar telas. O **contrato para o cliente assinar** é outro
documento, e não é este.

---

## 5. Usar em mais de um computador (acesso em rede)

A empresa pode ter mais de um computador usando o sistema — mas **os dados ficam
guardados em um só lugar**, para nunca haver risco de um computador sobrescrever a
informação do outro por engano.

### Como funciona

- **Um computador é o "principal"**: é nele que o sistema roda e onde os dados ficam
  salvos (siga a instalação normal, seção 2, nesse computador);
- **Os outros computadores não precisam instalar nada.** Basta que estejam ligados na
  mesma rede (Wi-Fi ou cabo) da empresa e usem um navegador de internet comum
  (Chrome, Edge, Firefox).

### Passo a passo para os outros computadores acessarem

1. No computador principal, com o sistema aberto, clique em **Configurações**;
2. Em **"Acesso de outros computadores"**, copie o endereço mostrado (algo como
   `http://192.168.1.42:8740`);
3. No outro computador, abra o navegador e cole/digite esse endereço na barra de
   endereços, como se fosse abrir um site;
4. Aperte Enter — o sistema abre normalmente, com os mesmos dados do computador principal.

Como existe **um único banco de dados** (no computador principal), o que uma pessoa
salva fica guardado lá e **aparece para as outras assim que elas abrem ou recarregam a
tela** (F5). A tela de quem já estava aberta **não muda sozinha**: o sistema não manda
aviso em tempo real. Não existe risco de dois computadores "brigarem" pela mesma
informação, porque não há cópias separadas para conflitar — todos estão olhando para o
mesmo lugar.

### Duas pessoas editando o mesmo registro

Se duas pessoas abrem **a tela de edição do mesmo cadastro** (cliente, fornecedor,
equipamento, unidade, conta, lançamento do caixa, ordem de serviço, plano de manutenção,
contrato ou relatório do contrato) e uma delas salva primeiro, a outra, ao tentar salvar,
**não apaga o que a primeira salvou**: nada é gravado, a tela de edição abre de novo já com
os dados atuais e um aviso amarelo diz "foi alterado por outra pessoa enquanto você
editava". Basta conferir e refazer a alteração, se ainda for necessária. O sistema só
considera "alterado" o que aquela tela edita (mudar outra coisa do mesmo cadastro, que a
tela não mostra, não gera o aviso). Pagamentos, devoluções, estoque e números de
contrato já eram conferidos na hora de salvar, com o dado mais recente, e continuam sendo.

### Por que não existe um botão de "Sincronizar"

Times que usam cópias separadas do banco de dados em cada computador precisam de um
botão de sincronização para juntar as alterações depois. Este sistema evita esse
problema por completo, usando um único computador como "dono" dos dados — por isso
não existe (nem é necessário) esse botão aqui. Isso também é mais seguro: não há cópias
para sobrescrever umas às outras, e a tela de edição avisa (e não grava) quando outra
pessoa já alterou o mesmo registro (veja acima).

Se o endereço mostrado em Configurações mudar (por exemplo, depois de o computador
principal se reconectar ao Wi-Fi), os outros computadores precisam usar o novo
endereço — vale a pena conferir essa tela se o acesso parar de funcionar.

### Liberar a porta no Windows (uma vez, só no computador principal)

Para os outros computadores conseguirem abrir o endereço, o Windows do computador principal
precisa deixar a porta **8740** entrar. **Isso é automático**: na primeira vez que o sistema é aberto
(pelo ícone da Área de Trabalho ou pelo `Iniciar Sistema de Locacao.bat`), a janela preta mostra "Liberando o acesso dos outros
computadores" e o Windows pede permissão de administrador — responda **Sim** (só desta vez; depois nada mais é perguntado).
Se você responder **Não**, o sistema abre do mesmo jeito, só neste computador, e não pergunta de novo (a escolha fica no arquivo
`data\rede_recusada.txt`); para liberar depois, dê duplo clique em **`Ferramentas\Liberar Acesso em Rede.bat`**.
A liberação cria uma regra que aceita
**só computadores da mesma rede** (Wi-Fi ou cabo, não importa se o Windows chama a rede de Pública
ou Particular) e também limita a essa rede as regras do Python que o Windows criou sozinho, abertas para qualquer endereço, quando
perguntou "Permitir acesso" (uma regra que já tem endereços escolhidos fica como está). Quem está fora da rede (internet, rede de visita) continua sem acesso.
Além do Windows, o próprio sistema recusa (com a tela "Acesso só pela rede da empresa") qualquer
endereço que não seja do computador ou de uma rede local (`SO_REDE_LOCAL` em `app/seguranca.py`). O sistema também só responde quando é chamado pelo
endereço em números (o de Configurações), pelo nome do computador (por exemplo `http://PC-DA-LOJA:8740`) ou por `localhost`. Um nome com ponto, como o de um site, abre a
tela "Endereço não reconhecido"; se a sua rede chama o computador por um nome assim, ponha-o em `APELIDOS_DO_COMPUTADOR`, no mesmo arquivo, e reinicie o sistema.

Para desfazer: no PowerShell, como administrador, `Remove-NetFirewallRule -DisplayName 'Sistema de Locacao - acesso pela rede local (porta 8740)'`.

---

## 6. Backup — como proteger os dados

**Backup é diferente de "acesso em rede".** Acesso em rede é sobre outros
computadores verem os dados atualizados. Backup é sobre ter uma cópia de segurança
para o caso de o computador principal ter um problema (pane, vírus, HD queimado,
exclusão acidental).

### Como fazer um backup

1. No computador principal, clique em **Configurações**;
2. Clique em **"Gerar backup agora"**;
3. Uma cópia do banco de dados é salva, com data e hora, dentro da pasta
   `data\backups`.

### Onde o backup fica salvo

Dentro da pasta do sistema, em `data\backups`. Cada backup é um arquivo com nome
parecido com `locacao_20260901_143500.db`.

### Conferência e aviso

Todo backup é **conferido logo depois de criado** (o sistema verifica se a cópia está
inteira); uma cópia danificada é apagada e o erro vai para **Atividade** (em
Configurações), nunca fica na lista como se fosse boa. Se um backup automático falhar
(disco cheio, banco ocupado), o sistema registra o erro e **tenta de novo em 15 minutos,
até 3 vezes**; depois volta ao ritmo normal (de 2 em 2 horas). Se o último backup tiver
**mais de 12 horas** (ou não houver nenhum), o **Dashboard mostra um aviso em vermelho**.

**Quando o sistema faz backup:** ao abrir (se o último já tem mais de 1 hora), **de 2 em 2 horas** enquanto
fica aberto e **ao fechar** (a janela preta fechada, Ctrl+C, a saída do Windows ou o desligamento do
computador): o que foi lançado nas últimas horas do dia fica guardado mesmo que o computador seja desligado
em seguida. Cada backup leva menos de 1 segundo.

**Selo de conferência.** Além de conferir que o arquivo está inteiro, o sistema **lê todas as tabelas
inteiras** ao criar o backup e grava dentro dele um selo (um resumo de todo o conteúdo). Quem tenta usar o
backup depois (Importar Backup, a cópia para o pendrive, `Restaurar Backup.bat`) tem o selo conferido: um
byte trocado dentro dos dados (um CPF que vira "XPF", um texto que deixa de poder ser lido), que a
conferência de integridade do SQLite sozinha não percebe, faz o backup ser **recusado**. Os backups feitos
antes desta versão não têm selo: continuam valendo, com um aviso amarelo, desde que o arquivo possa ser
lido inteiro.

**Se o computador cair no meio de um backup**, o arquivo fica com o final `.parcial` e só vira backup
(`.db`) depois de inteiro e conferido; na abertura seguinte o sistema separa o que ficou pela metade na
pasta `data\backups\incompletos` (nada é apagado) e o painel nunca mostra um backup pela metade como se
fosse bom.

**A limpeza dos backups antigos não depende do relógio do Windows.** A idade de um backup é medida pelo
backup mais novo do mesmo período, não pela data de agora; assim um relógio adiantado por engano não apaga
o histórico. A limpeza apaga no máximo 25 backups por vez. Se algum backup tiver **data do futuro**, o
Dashboard avisa em amarelo para conferir a data e a hora do computador: ele não conta como "último
backup" e não impede o backup da abertura. Depois de um fim de semana com o computador desligado, a limpeza
apaga de uma vez os backups que acabaram de passar de 30 dias: isso é normal, e a **Atividade** só escreve
"Limpeza dos backups: N backups com mais de 30 dias apagados." (a partir de 10 de uma vez). O pedido para
conferir a data e a hora do computador só aparece ali quando existe backup com data do futuro.

**As cópias feitas pelos botões têm limite.** Das cópias de **"Gerar backup agora"**, **"Exportar Backup"** e
**"Copiar backup para pendrive"**, ficam na pasta `data\backups` as 30 mais novas; as automáticas não entram nessa conta e nada
é apagado do pendrive. Clicar de novo em menos de um minuto, sem nada novo gravado, devolve a cópia que acabou de ser feita.

**Aviso de relógio diferente em todas as telas.** As datas que você digita nos formulários saem do relógio do computador de quem está com a tela
aberta, e o aviso de "data que ainda não chegou", os atrasos, os vencimentos e o login usam o relógio do computador onde o sistema roda. Quando você
abre o sistema de **outro** computador e os dois relógios diferem **mais de 10 minutos**, uma faixa amarela no alto da tela diz quanto e pede para
conferir a data e a hora do Windows nos dois (um dos dois está errado). No próprio computador do sistema os dois relógios são o mesmo e a faixa não aparece.

### Cópias feitas por outros programas (OneDrive, Histórico de Arquivos, antivírus)

Não deixe nenhum programa de fora copiar ou sincronizar a pasta `data` **enquanto o sistema está aberto**:
OneDrive, Google Drive, Dropbox, o Histórico de Arquivos do Windows ou um antivírus com cópia de segurança.
Esses programas copiam o arquivo do banco sem combinar com o sistema, e uma cópia tirada no meio de uma gravação
pode sair estragada (num teste de 16/10/2026, 2 de 183 cópias assim não abriam) — e só se descobre ao precisar dela.
Os backups feitos pelo próprio sistema não têm esse problema: são conferidos logo depois de criados.

O sistema avisa quando a pasta `data` está dentro de uma pasta do OneDrive, Dropbox, Google Drive, iCloud, Nextcloud,
ownCloud, pCloud ou MEGA: o aviso amarelo aparece em **Configurações**, no quadro Backup, e um registro entra em
**Atividade** a cada vez que o sistema abre. Se aparecer, mova a pasta do sistema para fora da nuvem (por exemplo
`C:\Users\seu-usuario\Locacao`, onde outra conta do Windows não consegue trocar os arquivos) ou tire a pasta `data` da sincronização. O Histórico de Arquivos do Windows e os antivírus não deixam
rastro no caminho da pasta, por isso o sistema não consegue avisar deles: confira você mesmo nas configurações desses
programas. Para ter uma cópia fora do computador, use o botão abaixo.

### Copiar para pendrive ou HD externo (recomendado)

Um backup que só existe no mesmo computador que pode ter o problema não protege contra
tudo (por exemplo, roubo, incêndio ou HD queimado). Por isso, em **Configurações**, no
quadro Backup, há o botão **"Copiar backup para pendrive"**:

1. Conecte o pendrive ou HD externo;
2. Escreva a pasta de destino (por exemplo `E:\Backups` — a pasta precisa já existir);
3. Clique em **"Copiar backup para pendrive"**. O sistema cria um backup novo na hora,
   copia para essa pasta e confere a cópia lá (tamanho, integridade e selo). A pasta fica
   lembrada para a próxima vez.

Junto com o backup o sistema coloca na mesma pasta **o programa** (um arquivo
`programa_locacao_(versão).zip`, criado uma vez por versão) e o roteiro **`COMO RECUPERAR.txt`**
(sempre o mais novo): com o pendrive em mãos dá para recuperar tudo sozinho, mesmo sem acesso ao
GitHub. O roteiro é o mesmo da seção abaixo, em texto simples.

**A cópia não leva as senhas.** O arquivo que sai do computador (pelo pendrive, pelo **"Exportar
Backup"** ou pelo **"Baixar"** da lista) vai sem as senhas embaralhadas e sem os logins abertos, para
quem achar o pendrive não poder descobri-las. Os backups da pasta `data\backups` continuam completos.
Se um dia você restaurar o sistema pela cópia, crie uma senha nova para cada usuário no
`Redefinir Senha.bat`.

Cada clique guarda um arquivo novo, com data e hora no nome; o sistema nunca apaga nada
da pasta do pendrive (apague as cópias antigas de lá quando quiser). Só são aceitas
pastas deste computador ou de pendrive/HD externo, fora da pasta do sistema — **pastas de rede não**, nem uma letra de disco que aponta para a rede (por decisão da
empresa, nada sai para rede ou nuvem). Faça isso com regularidade (por exemplo, uma vez
por semana).

### Como verificar se o backup existe

A tela de Configurações lista todos os backups já feitos, com data, hora e tamanho do
arquivo.

### Importar um backup pela tela de Configurações

O botão **"Importar Backup"** substitui todos os dados atuais pelos do arquivo escolhido (o
estado de antes é guardado automaticamente, com o nome `pre_importacao`). **Os usuários e as senhas de hoje continuam
valendo** (e quem está com o sistema aberto continua conectado): um backup antigo, ou de
outro computador, não recria usuários com senhas novas. Também continuam os deste computador: desde quando a
**Atividade** mostra os registros e a data da última cópia para fora (o aviso do Dashboard).

A troca é feita sem risco de deixar o banco pela metade: o arquivo novo é preparado ao lado do banco e
só então trocado por nome, de uma vez. Se o computador desligar nesse instante, o banco fica inteiro (o
antigo ou o novo). Enquanto o arquivo é conferido, os outros continuam usando o sistema. No fim, por alguns
segundos, quem tentar **salvar** espera; se os dados já tiverem sido trocados, vê que nada foi gravado e que
precisa abrir a tela de novo. Entra **uma importação por vez**: a segunda ao mesmo tempo recebe um aviso.
Se **outro programa** estiver com o arquivo do banco aberto (um antivírus, um programa de cópia de segurança), o
sistema tenta de novo por alguns segundos e, se não der, diz isso e pede para fechar esse programa; se o
**computador estiver sem espaço**, diz isso (e não deixa arquivo pela metade na pasta temporária). Em
qualquer recusa, o banco atual continua como estava e o motivo por inteiro fica em **Atividade**.

**Importar num computador novo e vazio** mantém os usuários que o sistema criou na primeira abertura (as
senhas novas, mostradas uma única vez na janela preta): as senhas de sempre **não voltam** por esse caminho.
Para um computador novo, prefira `Restaurar Backup.bat`, que traz de volta os usuários do backup (e as senhas, se ele for um dos completos, da pasta `data\backups`).
Se, apesar de tudo, o banco não abrir mais, a janela preta e o `data\logs\servidor.log` dizem **qual
backup usar** e o que fazer (o sistema não restaura nada sozinho).

### Como restaurar um backup (recuperar os dados)

Use este procedimento se os dados do sistema tiverem sido perdidos ou corrompidos, no computador
de sempre ou num computador novo (o roteiro completo, para imprimir ou levar no pendrive, é o
arquivo **`COMO RECUPERAR.txt`**, na pasta do sistema):

1. Feche o sistema (a janela preta), se estiver aberto;
2. Dê duplo clique em **`Ferramentas\Restaurar Backup.bat`**. Ele mostra os 10 backups mais novos,
   já conferidos (inteiro e com o selo batendo). Aperte Enter para usar o mais novo que está "ok",
   digite o número de outro, ou o caminho de um arquivo de backup (por exemplo, o do pendrive:
   arraste o arquivo para a janela preta);
3. Ele mostra a data e a hora do backup (**o que foi lançado depois dela precisa ser lançado de
   novo**) e pede para você digitar **SIM**. O banco de agora **não é apagado**: fica na pasta `data` com o
   nome `locacao_com_problema_(data e hora).db`, junto com os arquivos auxiliares dele;
4. Abra o sistema normalmente — os dados do backup escolhido estarão em uso, com os usuários e as
   senhas do backup. Se o backup é a cópia do pendrive ou uma baixada, ela não traz as senhas: o programa avisa, e você cria
   uma para cada usuário no `Redefinir Senha.bat`. Todos precisam entrar de novo: o backup não
   guarda os logins abertos.

**Jeito manual** (se o `.bat` não funcionar):

1. Feche o sistema, se estiver aberto;
2. Vá até a pasta `data\backups` e escolha o backup mais recente (ou o mais adequado,
   se o problema começou em uma data específica);
3. Copie esse arquivo;
4. Vá até a pasta `data` (um nível acima de `backups`) e renomeie o arquivo atual
   `locacao.db` para algo como `locacao_com_problema.db` (não apague — guarde
   por precaução);
5. **Apague também os arquivos `locacao.db-wal` e `locacao.db-shm`, se existirem**, na pasta `data`.
   Este passo é essencial: um deles esquecido ali (acontece quando o sistema caiu) faz a restauração
   falhar ("database disk image is malformed") ou trazer dados misturados do banco antigo;
6. Cole a cópia do backup dentro da pasta `data` e renomeie-a para `locacao.db` (confira que o nome
   não ficou `locacao.db.db`);
7. Abra o sistema normalmente — os dados do backup escolhido estarão em uso.

Se tiver qualquer dúvida nesse processo, é mais seguro pedir ajuda a alguém de
confiança antes de mexer nos arquivos, para não correr o risco de apagar o arquivo
errado.

---

## 7. Atualizar o sistema no futuro

Atualizar significa substituir os arquivos do **programa** (telas, cálculos, etc.) por
uma versão mais nova — os **dados da empresa não são afetados**, porque ficam
guardados separadamente, na pasta `data`.

### Antes de atualizar

Sempre faça um backup antes (seção 6) — é uma boa prática antes de qualquer
atualização, mesmo sendo baixo o risco.

### Como atualizar

A forma mais simples de obter uma versão nova é baixar os arquivos atualizados do
GitHub (mesmo processo do passo [2.1](#21-baixar-os-arquivos-do-sistema)) e substituir
os arquivos do programa pelos antigos, **sem tocar na pasta `data`**:

1. Fazer um backup (seção 6);
2. Baixar o ZIP mais recente do GitHub e extraí-lo (passo 2.1) em uma pasta separada,
   só para não misturar com a pasta antiga por engano;
3. Copiar os arquivos e pastas de dentro dessa pasta nova para dentro da pasta do
   sistema já instalada, substituindo os antigos — **exceto a pasta `data`**, que deve
   continuar a mesma (o Windows pergunta antes de substituir cada arquivo; para a
   pasta `data`, escolha "Não substituir" ou simplesmente não a copie);
4. Dar duplo clique de novo em `Preparar Ambiente.bat` (passo 2.4), caso a atualização tenha adicionado
   alguma peça nova;
5. Abrir o sistema normalmente.

**Reiniciar o sistema numa atualização sem acender o aviso de queda.** Se o sistema estiver aberto e você precisar
reiniciá-lo (por exemplo, encerrando o programa para o `Iniciar Sistema de Locacao.bat` abrir de novo), crie antes um arquivo
vazio chamado `reinicio_planejado` dentro de `data\logs`: o sistema sabe que foi de propósito, apaga o arquivo e não mostra
o aviso "O sistema foi reaberto depois de parar sem aviso" no Dashboard. O arquivo só vale por 10 minutos.

### Se algo der errado depois de atualizar

Como o backup foi feito antes, é sempre possível voltar para os arquivos de programa
anteriores e continuar usando os dados normalmente — os dados não dependem da versão
do programa.

---

## 8. Importar dados de uma planilha

O sistema começa **vazio**: sem equipamentos, sem clientes e sem contratos. Se a empresa já tem esses dados numa planilha do Excel, não é preciso digitar tudo de
novo: a tela **Configurações → Importar planilha** traz o catálogo de equipamentos, os clientes e as locações antigas de uma vez.

### Passo a passo

1. Em **Configurações**, clique em **Importar planilha** e depois em **Baixar a planilha modelo**;
2. Abra o arquivo baixado (`modelo-de-importacao.xlsx`) no Excel. Ele tem uma aba **Leia-me**, que explica cada coluna, e três abas para preencher:
   **Catálogo**, **Clientes** e **Locações**. Preencha só as que precisar (pode ser uma, duas ou as três) e **não mude os títulos da primeira linha**.
   Os títulos com `*` são obrigatórios. Dá para copiar e colar as colunas da planilha antiga da empresa para dentro do modelo;
3. Salve como `.xlsx` (Pasta de Trabalho do Excel), volte à tela **Importar planilha**, escolha o arquivo e clique em **Conferir a planilha**;
4. O sistema **confere tudo sem gravar nada** e mostra: quantos equipamentos, clientes e contratos são novos, quantos já existiam e a lista de problemas,
   cada um com a aba e o número da linha. **"Fica de fora"** quer dizer que aquela linha não vai entrar (por exemplo, equipamento de locação sem os quatro
   preços); **"Entra com ressalva"** quer dizer que entra, mas com algo para conferir depois (por exemplo, um equipamento que não está no catálogo);
5. Se quiser corrigir o que ficou de fora, ajuste a planilha e envie de novo. Quando estiver bom, clique em **Importar agora**. O sistema **faz um backup
   antes** (com `antes-importacao` no nome) e grava tudo de uma vez: ou entra tudo, ou nada.

### Regras da importação

- **Catálogo**: cada linha vira um equipamento. Equipamento de locação precisa dos quatro preços (diária, semana, quinzena e mês; 0 nos quatro = cortesia);
  equipamento de venda precisa do preço de venda. A forma de cobrar é **Por período** (preço fechado do período) ou **Por peça e dia**.
- **Clientes**: cada linha vira um cliente. CPF/CNPJ com a quantidade errada de números não impede a entrada: o cliente entra sem documento e o texto fica
  guardado como estava. UF, CEP e telefone inválidos também não impedem: o campo fica em branco (ou o telefone entra como estava escrito) e a conferência avisa.
- **Locações**: as linhas com o **mesmo número de contrato** formam um contrato só (uma linha por equipamento). O cliente é achado pelo CPF/CNPJ ou pelo
  nome; o equipamento, pelo nome igual ao do catálogo (sem diferença de acento ou maiúscula). As locações entram como **histórico**: contratos encerrados,
  sem valores, com a situação de pagamento da planilha (Pago, Pendente, Parcial, Não recebido, Cortesia, Não devolvido ou Não se aplica). A cobrança, o
  estoque e as contas a receber valem para os contratos feitos no sistema a partir daí.
- **Nada é duplicado**: equipamento com o mesmo nome, cliente com o mesmo CPF/CNPJ (ou, quando a linha não traz documento, com o mesmo nome) e contrato com
  o mesmo número já importado ficam como estão. Por isso dá para importar a mesma planilha de novo depois de corrigir o que ficou de fora.
- **Nada some em silêncio**: o que não foi encontrado (cliente, data ilegível, equipamento fora do catálogo, contrato sem equipamento) entra e vai para a
  **Fila de revisão** (seção [4.12](#412-fila-de-revisão)), onde se corrige com calma.
- Os textos respeitam os mesmos limites das telas (seção [9.1](#91-limites-dos-campos)). A planilha pode ter até 100.000 linhas por aba e 20 MB.
- O sistema lê **uma planilha por vez**, por até 3 minutos; os outros computadores continuam trabalhando enquanto isso. Uma planilha grande ou complicada demais é recusada
  com um aviso. A conferência vale por um dia, e só as **5 mais novas** ficam guardadas: se aparecer que ela não vale mais, envie a planilha de novo.

A importação fica anotada em **Configurações → Atividade**. Se algo saiu diferente do esperado, o backup `antes-importacao` volta o banco ao estado de
antes (seção [6](#como-restaurar-um-backup-recuperar-os-dados)).

---

## 9. Problemas comuns e o que fazer

| Situação | O que provavelmente aconteceu | O que fazer |
|---|---|---|
| A janela preta mostra "O sistema parou… Abrindo de novo em 5 segundos" | O sistema caiu (erro inesperado) e o `Iniciar Sistema de Locacao.bat` está abrindo de novo | Nada: ele volta sozinho em alguns segundos. Se acontecer repetidamente, avise quem cuida do sistema e mostre o arquivo `data\logs\servidor.log` (o motivo está nele) |
| O sistema "sumiu" e ninguém viu | Alguém fechou a janela preta, o programa que a abriu foi fechado, o Windows desligou ou foi encerrado à força | Abra de novo. Depois, olhe `data\logs\servidor.log`: a linha "parou SEM AVISO" diz a hora da última batida de vida; "o sistema vai parar: a janela foi fechada" (ou "saída do Windows", "desligando") diz o motivo quando o Windows avisou. Para não depender de janela nenhuma, o `Iniciar com o Windows.bat` abre o sistema sozinho toda vez que o computador liga |
| A janela diz "O sistema nao conseguiu abrir 3 vezes seguidas" | Algo impede o sistema de abrir (um arquivo danificado ou a pasta `data` indisponível) | Avise quem cuida do sistema e mostre `data\logs\servidor.log`; enquanto isso, o backup mais recente (seção 6) guarda os dados |
| Esqueci a minha senha | Ninguém lembra a senha de agora de uma conta | Dê duplo clique em `Redefinir Senha.bat` no computador onde o sistema fica (seção [3.4](#34-trocar-a-minha-senha-e-o-que-fazer-se-eu-esquecer)) |
| "Muitas tentativas erradas seguidas. Aguarde…" ao entrar ou ao trocar a senha | A senha foi errada 5 vezes seguidas para aquela conta **neste aparelho** (ou 20 vezes, somando várias contas) | Espere o tempo que a tela mostra (de 30 segundos a 10 minutos) e tente de novo com a senha certa. Nos outros aparelhos a pessoa entra normalmente; depois de 30 minutos sem erro a contagem recomeça |
| O navegador de **um** aparelho diz que a conexão foi recusada ou reiniciada, e os outros abrem normalmente | Aquele aparelho abriu conexões demais ao mesmo tempo (60; um navegador usa até 6), e o sistema recusa as novas dele para não travar os outros. O `data\logs\servidor.log` diz o endereço do aparelho | Feche e abra o navegador daquele aparelho. Se voltar a acontecer, há um programa com defeito (ou estranho) nele: tire-o da rede e avise quem cuida do sistema. Os números estão em `app/conexoes.py` |
| "O envio tem … MB e passa do limite desta tela" | O arquivo escolhido não é um backup do sistema, ou o formulário é grande demais | Confira o arquivo. O limite é de 500 MB para importar um backup e de 10 MB para as outras telas |
| O navegador não abre sozinho depois do duplo clique | O computador ainda está "ligando" o sistema por trás | Espere de 10 a 15 segundos. Se mesmo assim não abrir, digite `http://127.0.0.1:8740` manualmente no navegador |
| Aparece uma mensagem em inglês mencionando "port" ou "endereço em uso" | Já existe uma cópia do sistema aberta | Procure na barra de tarefas do Windows se o sistema já está aberto em outra janela, antes de abrir de novo |
| Caí na tela inicial com a faixa amarela "Essa tela não existe. Você está na tela inicial." | O endereço digitado ou colado na barra do navegador não existe (uma letra a mais, um endereço antigo, um link cortado) | Nada se perdeu: use o menu ao lado para ir à tela que queria. Um cliente ou contrato que não existe é outro caso: volta para a lista com o aviso vermelho "não encontrado" |
| "Não foi possível salvar as alterações" | O sistema não conseguiu gravar a informação no banco de dados | Verifique se a pasta `data` não foi movida, renomeada ou está sem espaço no disco. Tente salvar de novo |
| Faixa amarela no Dashboard: "O sistema foi reaberto depois de parar sem aviso" | O sistema foi encerrado à força (o programa foi fechado, o Windows o encerrou) ou parou por um erro, e o `Iniciar Sistema de Locacao.bat` abriu de novo | Quem estava lançando algo na hora (veja os horários na faixa) confere se o lançamento foi salvo e lança de novo se faltar; depois clique em "Entendi". Se acontecer repetidamente, avise quem cuida do sistema e mostre `data\logs\servidor.log` |
| "A situação desta conta mudou depois que a tela de pagamento foi aberta" (ou "O pagamento a mais deste contrato mudou…") | O pagamento (ou a devolução) já tinha sido registrado agora há pouco, por você num envio que ficou sem resposta ou por outra pessoa, e a tela estava velha | Nada foi gravado. Olhe a lista de pagamentos já registrados na tela e lance só o que ainda faltar |
| "O computador está sem espaço" | O disco onde ficam os dados está cheio; o que acabou de ser feito **não foi gravado**, o que já estava gravado continua lá | Libere espaço (arquivos que não usa, Lixeira, fotos e vídeos para um pendrive) e refaça a última operação |
| "O sistema está ocupado" | Outro programa (cópia de segurança, antivírus) ou outra janela do sistema está usando o arquivo do banco neste instante | Espere alguns segundos e tente de novo. Se continuar, reinicie o computador e avise quem cuida do sistema |
| "O sistema não consegue usar o banco de dados" | O arquivo do banco está bloqueado por outro programa, numa pasta que só deixa ler, ou o disco/pendrive onde ele fica falhou | Tente de novo daqui a pouco; se continuar, avise quem cuida do sistema (os backups estão em `data\backups`) |
| "O banco de dados está danificado" | O SQLite achou o arquivo do banco estragado | **Pare de usar o sistema**, não apague nada da pasta `data` e avise quem cuida dele: a seção 6 ("Como restaurar um backup") diz como voltar a um backup |
| "Endereço não reconhecido" ao abrir o sistema | O sistema foi chamado por um nome que não é deste computador (um nome com ponto, como o de um site) | Use o endereço mostrado em Configurações. Se a rede chama o computador por esse nome, veja a seção 5 (`APELIDOS_DO_COMPUTADOR`) |
| Outro computador não consegue acessar pela rede | O endereço de rede mudou, ou os computadores não estão na mesma rede | Confira o endereço atual em Configurações no computador principal; confirme que os dois computadores estão na mesma rede Wi-Fi/cabo |
| Um número de contrato ou relatório "já está em uso" | Esse número já foi usado em outro contrato | Escolha um número diferente, ou confira se o contrato já existe em Contratos antes de criar um novo |
| Os dados parecem ter sumido | A pasta `data` foi movida, apagada ou trocada | Restaure o backup mais recente (seção 6) |
| Aparece "Algum campo ficou em branco ou com valor inválido" | O formulário chegou com um campo vazio ou com texto onde devia ter número (uma tela aberta há muito tempo, por exemplo) | Volte à tela, confira os campos e tente de novo — nada foi gravado |
| Aparece "… está com N caracteres; o máximo é M" | Um texto passou do limite do campo (seção 9.1) | Escreva de forma mais curta |
| Aparece "Registro não encontrado." | O endereço aponta para um cadastro que não existe (ou foi apagado) | Volte à lista e procure de novo |
| Aparece "Não foi possível gravar: já existe um registro com esses dados" | Dois envios com o mesmo número chegaram juntos (de dois computadores, por exemplo) e só um pôde ser gravado | Recarregue a tela, confira se o primeiro foi gravado e, se precisar, use outro número |

### 9.1. Limites dos campos

Para evitar erros de digitação (um zero a mais, um texto gigante colado por engano), o sistema
recusa — com uma mensagem, sem gravar nada e sem cortar o texto — o que passa destes limites:

(Nas telas, o próprio campo para de aceitar a digitação nesses limites; o servidor continua conferindo ao gravar. Quem COLA um texto maior vê, embaixo do campo, quantos caracteres ficaram de fora.)

- **Textos:** títulos, descrições, categorias, nomes e responsáveis até **120** caracteres;
  endereços e motivos até **200**; observações e textos longos (problema, causa, serviço realizado,
  peças, condição dos equipamentos) até **500**; números e códigos (contrato, relatório,
  patrimônio, número de controle) até **40**; telefone e CNPJ dos dados da empresa até **30**; telefone de cliente e de fornecedor (com a anotação) até **150** e e-mail até **254**;
- **UF:** só as 27 siglas de estado (`sp` vira `SP`); em branco continua valendo;
- **Frete e acréscimo do contrato:** até R$ 1.000.000,00; **valores e preços:** até R$ 100.000.000,00;
- **Datas à frente de hoje:** a data de um relatório (remessa, devolução, troca, assistência) mais de
  **30 dias** à frente de hoje, e o início de um contrato mais de **1 ano** à frente de hoje, só valem
  se a pessoa confirmar a pergunta da tela ("A data está certa?"); o servidor confere de novo e recusa
  sem a confirmação;
- **Manutenção:** horímetro até **200.000 h**; plano preventivo a cada até **20.000 h**,
  **60 meses** ou **1.825 dias em campo**; datas entre os anos **2000 e 2100**;
- **Itens do contrato:** uma linha com equipamento e quantidade negativa ou período inválido recusa
  o contrato inteiro, dizendo qual é a linha; linhas em branco (ou com quantidade zero) são ignoradas;
- **Contas a receber e a pagar:** o cliente ou o fornecedor escolhido precisa existir (cadastro
  inativo continua valendo).

Se nenhuma dessas situações resolver o problema, anote exatamente a mensagem que
aparece na tela (uma foto/captura de tela ajuda muito) antes de pedir ajuda técnica —
isso agiliza bastante a solução.

---

## 10. Para quem for mexer no código (parte técnica)

Esta seção é só para quem for dar manutenção no sistema — não é necessária para o uso
do dia a dia.

### Tecnologia utilizada

- **Python + FastAPI** — o "motor" que roda o sistema localmente;
- **SQLite** — banco de dados local, guardado em um único arquivo (`data/locacao.db`),
  sem necessidade de instalar um servidor de banco de dados separado;
- **HTML/CSS/JavaScript simples** — a interface, sem frameworks pesados de front-end;
- O sistema abre no **navegador padrão do computador** (Chrome, Edge, etc.) — não é
  necessário instalar nenhum programa de navegador separado, só usar o que já existe.

Deliberadamente, o projeto **não usa** n8n, APIs externas, filas de mensageria,
bancos de dados remotos, nem qualquer dependência de internet — tudo roda localmente,
por decisão de projeto (simplicidade, estabilidade e menor custo de manutenção).

### Estrutura de pastas

```
Sistema de Locacao/
├── README.md                  # este manual
├── LICENSE                   # a licença de uso (MIT)
├── requirements.txt           # lista de peças (bibliotecas Python) necessárias
├── run.py                     # ponto de entrada — inicia o servidor, escolhe a porta e diz por que parou (data/logs/servidor.log)
├── requirements-lock.txt      # as MESMAS peças com a versão exata de cada uma (é o que o Preparar Ambiente.bat instala)
├── Ferramentas/               # TODOS os arquivos de duplo clique (.bat); cada um começa com cd /d "%~dp0.." (a raiz do sistema é a pasta de cima)
│   ├── Iniciar Sistema de Locacao.bat     # o do dia a dia; abre o sistema de novo se ele cair
│   ├── Preparar Ambiente.bat      # cria a pasta .venv e instala as peças (uma vez)
│   ├── Liberar Acesso em Rede.bat # abre a porta do sistema no Windows só para a rede local (o Iniciar chama na primeira vez)
│   ├── Iniciar com o Windows.bat  # liga o início automático (e Nao iniciar com o Windows.bat desliga)
│   ├── Redefinir Senha.bat        # para quem esqueceu a senha: define uma nova no computador do sistema (chama tools/redefinir_senha.py)
│   ├── Criar Usuario.bat          # cria um usuário novo no computador do sistema (chama tools/criar_usuario.py)
│   ├── Restaurar Backup.bat       # troca o banco por um backup conferido, sem apagar o de agora (chama tools/restaurar_backup.py)
│   └── Criar Atalho na Area de Trabalho.bat  # cria o atalho do sistema na Área de Trabalho
├── .gitignore                 # arquivos que não vão para o GitHub (dados reais)
├── app/
│   ├── main.py                 # monta a aplicação: login, tratadores de erro, envio repetido, backup ao abrir
│   ├── auth.py                 # login, sessões (guardadas no banco), bloqueio por tentativas erradas e troca/redefinição de senha
│   ├── database.py             # conexão, transação de escrita, upgrades de esquema, PRAGMA optimize
│   ├── migracoes.py            # as migrações numeradas do banco (a partir da 5) e quem as executa, uma vez só e tudo-ou-nada
│   ├── schema.sql              # estrutura das tabelas, índices e gatilhos do banco de dados
│   ├── validacao.py            # limites e conferências dos formulários (tamanhos, datas, valores)
│   ├── edicao_simultanea.py    # aviso de "alterado por outra pessoa" nas telas de edição (versão do registro, conferida ao salvar)
│   ├── seguranca.py            # cabeçalhos de segurança, origem do pedido que grava e o que pode ser digitado num campo (valem para o sistema inteiro)
│   ├── dinheiro.py             # contas em centavos (somar, multiplicar, arredondar sem erro de centavos)
│   ├── utils/                  # regras do sistema, divididas por assunto (a fachada __init__.py junta tudo: `from app.utils import nome` funciona para qualquer nome)
│   │   ├── apresentacao.py     #   formatos de moeda e data, rótulos, mensagens, ordenação, endereço de rede e o contexto das páginas
│   │   ├── cadastros.py        #   documento, telefone, e-mail, CEP, cadastro repetido e exclusão de equipamento
│   │   ├── cobranca.py         #   preço por período e cobrança das devoluções
│   │   ├── contratos.py        #   status do contrato, cronologia dos relatórios, saldo em campo, pendências e restrição do cliente
│   │   ├── estoque.py          #   equipamentos em campo: uso, estoque, patrimônios, situação e histórico das unidades
│   │   ├── guia_da_revisao.py  #   o guia da Fila de revisão; semelhanca.py = textos parecidos; uniao_de_clientes.py = união de cadastros repetidos
│   │   └── contas_do_contrato.py #  o dinheiro do contrato: contas a receber, recebimentos e parcelas
│   ├── caixa.py                # editar e excluir lançamentos do Caixa
│   ├── agenda.py               # o quadro "Hoje e amanhã" do Dashboard (entregas, retiradas e contas do dia)
│   ├── resumo_locacao.py       # o Resumo de Locação de um cliente; documento_word.py e documento_saidas.py geram o Word, a prévia e o PDF
│   ├── erros_do_banco.py       # a frase em português de cada erro do banco; queda_do_sistema.py = o aviso de que o sistema parou sem aviso
│   ├── faturamento.py          # faturamento por mês e por equipamento (relatórios)
│   ├── exportacao.py           # os relatórios em Excel (.xlsx) e PDF (A4 na horizontal), com seções (uma aba/tabela por seção); o CSV fica em routers/relatorios.py
│   ├── relatorios_dados.py     # os dados dos relatórios de operação: contratos antigos pendentes, equipamentos em campo, devoluções vencidas, vendas de acessórios, contas a pagar
│   ├── manutencao/             # regras do módulo de Manutenção, divididas por assunto (a fachada __init__.py junta tudo: `manut.nome` nas páginas continua igual)
│   │   ├── base.py             #   rótulos, limites e pequenas funções de apoio
│   │   ├── disponibilidade.py  #   "bloqueia locação" (o que segura uma unidade ou um equipamento)
│   │   ├── horimetro.py        #   leituras do horímetro
│   │   ├── planos.py           #   planos preventivos
│   │   ├── ordens.py           #   ordens de serviço, custos e histórico
│   │   └── painel.py           #   resumo do Dashboard, alertas e indicadores
│   ├── backup.py               # backup automático, conferência de integridade e cópia para pendrive
│   ├── relogio.py              # a tolerância entre dois relógios (10 minutos): aviso de backup e de login com data do futuro e a faixa de relógio diferente
│   ├── versao.py               # a versão do sistema (código curto do Git) para Configurações e /saude
│   ├── routers/                # uma rota por módulo (clientes, locações, conta, saude, etc.); os relatórios do contrato (remessa, devolução, troca,
│   │                           #   assistência) ficam em relatorios_devolucao.py, com o mesmo prefixo /locacoes do contrato
│   ├── templates/              # páginas HTML (Jinja2)
│   ├── static/css/             # style.css = identidade visual de todas as telas; login.css e erro.css = só das telas de login e de erro (nenhuma tela leva <style> dentro dela)
│   ├── static/js/              # todo o JavaScript do sistema (base.js em todas as telas; um arquivo por tela; calculo.js = a conta do preço)
│   ├── static/img/             # logo
│   ├── static/fonts/           # fonte Inter em WOFF2, comprimida (licença SIL OFL, com o OFL-Inter.txt) — servida pelo próprio sistema, sem internet
│   ├── importacao.py           # importação por planilha (Configurações → Importar planilha): a planilha modelo, a conferência e a gravação; a tela fica em routers/importacao_planilha.py
│   └── migration/
│       └── sanitizar_clientes.py # junta cadastros de clientes duplicados (pode rodar depois de uma importação)
├── tests/                     # testes automáticos (python tests/rodar_tudo.py)
├── tools/redefinir_senha.py   # o script do Redefinir Senha.bat (testes em tests/test_redefinir_senha.py)
├── tools/criar_usuario.py     # o script do Criar Usuario.bat (testes em tests/test_criar_usuario.py)
├── tools/restaurar_backup.py  # o script do Restaurar Backup.bat (testes em tests/test_restaurar_backup.py)
├── COMO RECUPERAR.txt         # o roteiro para recuperar os dados sozinho (vai junto com o backup para o pendrive)
├── tools/limpeza/             # limpeza dos dados reais (simula por padrão, faz backup, anota tudo e DESFAZ): limpeza.py e executar.py (testes em tests/test_limpeza_dos_dados.py)
├── tools/retrato/             # retrato do comportamento: antes_depois.py, retratar.py, comparar.py (ver "Retrato do comportamento")
└── data/                      # NÃO vai para o GitHub — dados reais da empresa
    ├── locacao.db
    ├── backups/
    └── logs/
```

**Onde pôr uma função nova.** `app/utils/` e `app/manutencao/` são pacotes: cada arquivo cuida de um assunto, e o `__init__.py` (a "fachada") só junta tudo, então quem usa
`from app.utils import nome` (ou `manut.nome`, nas páginas) não precisa saber em que arquivo o nome mora. Ponha a função no arquivo do assunto dela, importe do arquivo
(`from app.utils.cobranca import ...`) e nunca da fachada dentro do próprio pacote, e acrescente o nome à linha do arquivo na fachada. Cada arquivo só pode usar os que vêm
antes dele na lista de camadas que está no começo da fachada (isso evita importações em círculo). `tests/test_pacote_utils.py` e `tests/test_pacote_manutencao.py` conferem
tudo isso. Ao mexer com `mock.patch`, aponte para o arquivo onde o código mora (por exemplo `app.utils.apresentacao.get_connection`), porque a fachada é só uma cópia do nome.

**Mudar uma tabela ou os dados do banco (migrações numeradas).** O arquivo do banco guarda, dentro dele (`PRAGMA user_version`), o número da última migração já feita. Ao abrir o
sistema, ou ao importar um backup, `app/migracoes.py` roda em ordem as migrações de número maior que o do arquivo, cada uma tudo-ou-nada: se uma falha no meio, o que ela já tinha
feito é desfeito, o número não avança e o sistema não abre com o banco pela metade (o erro vai para o `servidor.log`). Até a versão 4 é o "legado" (colunas e tabelas novas, que
`database.ensure_schema_upgrades` e o `schema.sql` repetem com segurança em toda abertura). **Para uma mudança nova**: escreva a função (que recebe a conexão e é segura de repetir),
acrescente uma linha ao fim de `migracoes()` com o próximo número e um título que diga o que muda, e escreva o teste em `tests/test_migracoes.py`; **nunca** mude o número nem o que
uma migração já publicada faz (corrija com uma nova). Hoje o banco em dia está na versão **8**.

**Segurança (o que vale para o sistema inteiro).** `app/seguranca.py` guarda as conferências que não dependem de uma tela: (1) os **cabeçalhos** que saem em toda resposta (nada de moldura
de outro site, nada de adivinhar o tipo do arquivo; sem `no-store`, de propósito); (2) **de onde veio o pedido que grava**: o navegador diz a origem do pedido e o `exigir_login` recusa
(403) o que não vem do próprio endereço do sistema; (3) **o que se pode digitar**: toda gravação de formulário passa por `conferir_textos_do_formulario`, que recusa caractere de
controle (nulo, retorno de carro, inversor de sentido) em qualquer campo e quebra de linha em todo campo que não é uma `<textarea>` (os nomes saem dos próprios templates, então uma
caixa nova de várias linhas precisa de `name` fixo, e o teste confere). (4) **o tamanho do pedido**: `limite_do_pedido` diz quantos
bytes cada tela aceita (64 KB sem login, 10 MB nas telas comuns, mais nas que recebem arquivo) e o `PorteiroDoSistema` corta o que passa enquanto chega; tela nova que recebe arquivo maior
precisa entrar em `_LIMITES_PROPRIOS`. O login (`app/auth.py`) conta os erros por usuário e aparelho e confere no máximo 4 senhas ao mesmo tempo (`tests/test_limites_da_entrada.py`). (5) **por que nome o sistema foi chamado**: `chamado_por_nome_de_fora` recusa (403) o nome de um site da internet (`tests/test_nome_do_sistema.py`). Fora dali: o aviso do endereço (`?msg=`) leva uma **assinatura** (`url_com_aviso` / `redirect_msg`), então um
link montado à mão não mostra frase nenhuma — nunca monte `?msg=` na mão; todo JSON que vai para dentro de uma tela sai de `json_para_tela` (nunca `json.dumps(...).replace(...)`);
texto de fora entra na tela pelo JavaScript com `textContent`, nunca dentro de um `innerHTML`; e o CSV passa por `celula_de_csv` (célula que começa com `=`, `+`, `-` ou `@` ganha um
apóstrofo). Tudo isso tem teste em `tests/test_seguranca_parte1.py`. **Trava de conteúdo (CSP)**: `POLITICA_DE_CONTEUDO` em `app/seguranca.py` manda o navegador executar só JavaScript do próprio sistema e carregar imagem, fonte e dado só do próprio sistema (o `style="..."` de um elemento continua aceito). Por isso as telas nunca levam `<script>`, `<style>`, atributo `onclick=` nem `javascript:` dentro delas, e o JavaScript nunca usa `eval` (`tests/test_trava_de_conteudo.py` confere). `MODO_DA_CSP` está em `"bloquear"` desde 07/10/2026 (decisão do dono, depois de abrir 42 telas e usar os botões da Calculadora, da remessa, a busca e o tema num navegador de verdade, sem nenhuma violação): o navegador barra de verdade o que a política não permite, e cada defeito diferente vira UMA linha `[CSP]` em `data/logs/app.log` (sem a consulta do endereço; `app/routers/csp.py`). Para ver os avisos: `findstr "[CSP]" data\logs\app.log`. **Se uma tela deixar de funcionar** (um botão que não responde, uma lista que não carrega) e houver linha `[CSP]` no registro, troque a palavra de volta para `"observar"` (só avisa, não bloqueia) e reinicie o sistema; `"desligada"` tira a trava. Ações sensíveis da tela de Configurações (backup, exportação, download e importação) vão para o registro de atividade. **Rede e importação**: o sistema só atende o próprio computador e endereços de rede local (`acesso_de_fora_da_rede`, em `app/seguranca.py`; a internet recebe a tela "Acesso só pela rede da empresa"), e a **importação de backup recusa** um arquivo com gatilho, visão ou regra automática de tabela que o `app/schema.sql` não cria (a mesma conferência do `Restaurar Backup.bat`: `objetos_de_fora_do_esquema`, em `app/backup.py`; um gatilho é um programinha que o banco roda sozinho). Se um dia o esquema ganhar um gatilho novo, basta pô-lo no `schema.sql`: a lista do que é "do sistema" sai dali (testes em `tests/test_seguranca_parte3.py`). **Se mudar o TEXTO de um gatilho que já existe no `schema.sql`**, backups antigos com o texto velho passam a ser recusados: faça a mudança por migração e deixe o texto antigo aceito.

**Limpeza dos dados reais (`tools/limpeza`).** Uma ferramenta de linha de comando, não parte do sistema: `python tools/limpeza/executar.py --dados data` SÓ SIMULA (roda numa cópia do banco, mostra
quantas linhas cada passo mudaria e escreve as listas para conferir em `data/limpeza_simulada`); `--aplicar` faz antes um backup (`locacao_antes-limpeza-dos-dados_...db`), aplica e
anota cada linha mudada na tabela `limpeza_historico` (lote = data e hora); `--desfazer LOTE` devolve tudo ao que era. Os passos (`--passos a,b,c`): `contrato_vazio`, `documentos`,
`telefones` (só a escrita: nenhum dígito muda), `fila_clientes`, `fila_contratos`, `fila_ruido` e `atividade` (o registro da tela Atividade começa a valer de agora em diante, pela chave
`atividade_desde` em `config`; o `atividade.log` e o `app.log` não são apagados e uma cópia vai para `data/logs/arquivo`). Nada é unido nem apagado além do contrato totalmente vazio; o que precisa de decisão
humana vai para a Fila de revisão com o texto "[cliente:123]" / "[contrato:456]", que a Fila mostra como link para o outro cadastro. Rodar de novo não repete nada.

**Edição simultânea.** `app/edicao_simultanea.py` calcula a "versão" de um registro (um código curto das colunas que a tela de edição grava, mais, para contrato e relatório, a lista
de itens e movimentações). A tela de edição a leva escondida (`<input name="versao">`, posto pela rota que abre a tela) e a rota que grava confere com `alterado_por_outra_pessoa(...)`
logo depois de ver que o registro existe, antes de qualquer outra coisa: se mudou, `recusa_de_edicao_simultanea(...)` desfaz e volta para a tela de edição com aviso amarelo
(amarelo de propósito: o texto digitado não volta sozinho). **Tela de edição nova**: acrescente a tabela e as colunas em `COLUNAS`, o campo `versao` na rota (POST e GET) e no
formulário; `tests/test_edicao_simultanea.py` recusa uma rota `.../editar` sem o campo `versao` e um formulário de edição sem o campo escondido.

**Regras que moram num lugar só** (cada uma tem um teste que acusa quem escrever a regra de novo à mão):

- **Número do contrato** (o do contrato, senão o original da planilha antiga, senão o do sistema, senão um traço): `numero_do_contrato(linha)` em Python, `{{ linha|numero_do_contrato }}`
  nos templates e `numero_do_contrato_sql("l")` dentro de uma consulta (todos em `app/utils/apresentacao.py`). Nunca escreva `numero_contrato or numero_original ...` nem o `COALESCE`
  (`tests/test_numero_do_contrato.py`). As buscas por número, que procuram nos três campos, são outra coisa e continuam escritas à parte.
- **Consultas longas**: uma consulta de 70 letras ou mais não pode estar escrita igual em dois arquivos; faça uma função (ou uma constante de SQL) e use nos dois
  (`tests/test_consultas_unicas.py`). As de uma linha ("buscar o cliente pelo código") podem se repetir.
- **Rótulos dos campos**: todo `<label>` de um formulário leva `for="campo-nome"` e o campo `id="campo-nome"`, para que clicar no nome leve o cursor ao campo e o leitor de tela
  saiba o nome. Ficam sem ligação só os campos de linhas que se repetem (itens do contrato, linhas de relatório) e os de nome repetido na tela. `tests/test_rotulos_ligados.py` e o
  teste que abre todas as telas conferem que nenhum rótulo aponta para o nada e que nenhum `id` se repete.
- **Tamanho das funções**: nenhuma função de `app/` passa de 120 linhas (`tests/test_tamanho_das_funcoes.py`). Quando uma crescer demais, divida em passos com nome que diz o que
  conferem ou gravam. Nas rotas de salvar, cada passo de conferência devolve a resposta de recusa (ou `None`) e a rota fecha a conexão e a repassa; a ordem das conferências é a
  ordem das mensagens (a primeira que falha é a que a pessoa vê), então não a troque. Salvar e corrigir um relatório compartilham só o que é idêntico, por meio do objeto
  `_Formulario` (um teste confere que ele acompanha os campos das duas rotas).
- **Cálculo do valor de um item** (preço x quantidade x período): existe em Python (`calcular_valor_item`) e em JavaScript (`app/static/js/calculo.js`, que a Calculadora e o novo
  relatório carregam). Mude as duas juntas: `tests/test_paridade_do_calculo_js_python.py` compara as duas com milhares de combinações (usa o Node; onde ele não está instalado o
  teste é pulado e avisa) e acusa quem escrever a fórmula de novo dentro de uma tela.
- **JavaScript fora das telas**: nenhuma tela (`app/templates/`) leva código JavaScript, atributo `onclick`/`onchange`/`onsubmit` nem endereço `javascript:`
  (`tests/test_javascript_fora_das_telas.py`, e todas as telas abertas conferem isso). O código mora em `app/static/js/` (um arquivo por tela; `base.js` vale para todas) e a tela
  só aponta para ele com `<script src="/static/js/x.js">`. O que o servidor precisa passar ao JavaScript (listas, valores) vai num bloco de **dados**, não de código:
  `<script id="dados-da-pagina" type="application/json">{...}</script>`, e o arquivo lê com `JSON.parse(document.getElementById("dados-da-pagina").textContent)` (o teste confere que
  as chaves que o arquivo lê são as que a tela manda). No lugar dos atributos de evento use os `data-` que o `base.js` entende: `data-envia-ao-mudar` (filtro que envia o formulário
  ao mudar), `data-confirma="mensagem"` (pergunta antes de enviar, no formulário ou no botão) e `data-confirma-modelo="...{campo}..."` (a pergunta com o que está escrito no campo).
  A pergunta aparece na **janela do próprio sistema** (um `<dialog>` montado pelo `base.js`), não na caixa do navegador: `data-confirma-titulo` põe o nome do registro no título e `data-confirma-acao` o texto
  do botão ("Excluir contrato"); num script use `perguntar(texto, {acao})` ou `avisar(texto)`, nunca `confirm` nem `alert` (`tests/test_janela_de_pergunta.py`).
  Isso deixa o sistema pronto para a proteção CSP (o navegador só executar JavaScript dos arquivos do próprio sistema), que está **ligada** (modo `"bloquear"`). Os arquivos são entregues com
  `Cache-Control: no-cache`: ao salvar um `.js` basta recarregar a página.
- **Estilo escrito dentro da tela (`style="..."`)**: evite. O que se repete já tem uma peça pequena no fim do `style.css`, com o prefixo `u-` (`u-mt-3` = espaço acima de 12 px,
  `u-mb-2`, `u-m0`, `u-flex`, `u-centro`, `u-gap-2`, `u-negrito`…): os números são os da régua de espaços (4, 8, 12, 16, 24 e 32 px, `--sp-1` a `--sp-6`), e a lista é só das peças que
  alguma tela usa (precisou de outra, acrescente no CSS). Elas têm `!important` para valer tanto quanto o `style` valia, menos `u-flex` e `u-inline`: o `display` é ligado e desligado por
  script. Continuam escritos na tela o `display:none` que um script liga e desliga, os valores calculados no servidor (largura de barra) e os tamanhos únicos de uma tela só.
  `tests/test_estilos_nos_modelos.py` trava: nenhum modelo ganha `style`, nenhum espaço fora da régua entra, o que já tem peça não se escreve de novo e peça sem uso sai do CSS. (Essa trava é também o
  COD-03 da análise de 16/11/2026, "travar os estilos escritos nas telas": a conta por modelo só pode descer; hoje são 109 `style` e nenhum fora da régua, contra os 335 e 89 que a análise mediu.)
- **Altura de botões e campos**: campo de uma linha (texto, número, busca, senha, data, lista…) e botão normal medem **44 px** (`--h-controle`); o botão pequeno de tabela (`.btn-sm`),
  **36 px** (`--h-controle-sm`), seja link, botão ou `<summary>`. A caixa de texto de várias linhas, o campo de arquivo e as caixas de marcar ficam de fora; o campo de busca do menu lateral
  tem altura própria. `tests/test_alturas_de_campos_e_botoes.py` confere o CSS.
- **Botão trabalhando e botão desligado** (22/12/2026): enquanto grava, o botão mostra um giro e fica **do mesmo tamanho** (o texto vira "Salvando..." só para o leitor de tela); Buscar e os filtros mostram o mesmo giro,
  sem travar. Quem liga e desliga é o `base.js` (`aria-busy`). Botão desligado não muda de cor com o mouse. `tests/test_estado_de_carregamento.py` e `tests/test_scripts_das_telas.py` travam.
- **Transparência média, com reserva sólida** (escolha do dono em 22/12/2026): 86% sólido, só no que flutua (menu Exportar, resultado da busca do menu, cabeçalho fixo e barra de salvar; `--vidro`, `--vidro-fundo` e `--desfoque`), e de leve no botão neutro (`--neutro`).
  Tudo volta a ser sólido no papel, no alto contraste, com os efeitos de transparência do Windows desligados e num navegador sem suporte. Botão que grava, campo, tabela, cartão, aviso e barra lateral
  nunca são transparentes. `tests/test_transparencia_com_reserva.py` trava e mede o contraste do texto no pior caso.
- **Menu e cabeçalho fixos** (22/12/2026): só o miolo do menu rola (`.nav-itens`); a busca e **Minha conta** e **Sair** ficam sempre à vista. No celular o menu aberto cobre a tela, os itens têm 44 px e a página
  de trás fica parada e fora do alcance do Tab (`inert`, no `base.js`). No computador o cabeçalho **que tem botões** (`.page-head` com `.page-actions` dentro) acompanha a rolagem; sem botão, no celular, em
  janela com menos de 600 px de altura e no papel ele rola com a página. `tests/test_moldura_do_sistema.py` trava.
- **Barra de salvar** (22/12/2026): nos quatro formulários longos (contrato, relatório, ordem de serviço e Registrar pagamento) o botão que grava mora em `.barra-acoes`, com um resumo curto ao lado
  (`.barra-resumo`: o total, ou o tipo e as peças). Ela fica presa embaixo da tela até o fim do formulário aparecer. Com menos de 480 px de altura (celular deitado, teclado aberto) e no papel ela não se
  prende. O campo em foco e a mensagem de erro dele nunca param atrás dela. `tests/test_contrato_no_balcao.py` trava.
- **Ficha do contrato** (22/12/2026): "+ Novo relatório" e "Registrar devolução" ficam no cabeçalho, com o endereço da obra. A coluna "Descrição original" só aparece quando algum item tem descrição
  diferente do nome no catálogo; "Dados originais preservados" só no contrato que veio da planilha; os ajustes manuais da situação ficam em "Ajustar à mão", que já vem aberto se há um ajuste valendo.
- **Listas em cartões** (22/12/2026): Contratos, Clientes, Contas e caixa e Equipamentos viram cartões quando o quadro da tabela tem menos de 900 px (celular, tablet, janela estreita): nome, valor, situação e botão
  à vista, sem rolar de lado, e a linha "Ordenar por" no lugar do cabeçalho. No papel e na tela larga continua tabela. Quem escolhe é o CSS (`.tabela-cartao.cartao-compacto`, `@container`), sem script.
- **Mais filtros** (22/12/2026): em lista com três filtros ou mais, no celular ficam só a busca e o botão; o resto abre em "Mais filtros", já aberto se algum filtro estiver ligado (`.mais-filtros`, um `<details>`; no computador
  os campos seguem na barra). Em **Contas a receber**, o formulário de lançar fica atrás de "+ Nova conta a receber" e reabre preenchido se o sistema recusar. Nos **relatórios** que rolam de lado, a primeira coluna fica parada.
  `tests/test_listas_em_cartoes.py` trava tudo isto.
- **Plaqueta** (22/12/2026): em lista ou tabela, o número do contrato e o do patrimônio vão sempre na plaqueta (`.plaqueta`, o contorno fino com letra de máquina), também nos relatórios (colunas "Contrato" e "Número"),
  na Fila de revisão e na busca do menu. Em frase, título e descrição de conta continua texto. `tests/test_plaqueta_nas_listas.py` trava.
- **Larguras de corte** (22/12/2026): a tela só muda de forma em 480, 700, 900 e 1200 px, com duas exceções medidas (1300 e 1650 px). Regra nova usa uma dessas (`tests/test_estilos_nos_modelos.py`).
- **Cor dos botões**: **azul** (`btn-primary`) em todo botão que **grava** um formulário, ao criar ou ao editar (Salvar, Gerar contrato, Salvar relatório, Abrir ordem de serviço, Lançar,
  Confirmar pagamento…), e também em Buscar, Filtrar e Entrar; **cinza claro** (`btn-accent`, texto azul-marinho) só para **abrir ou começar algo novo**: o link "+ Novo cliente", "+ Novo contrato", "+ Nova ordem
  de serviço"… que leva a uma tela de cadastro, e o botão que só acrescenta uma linha num formulário ainda não enviado ("+ Adicionar equipamento novo"); **vermelho** (`btn-danger`) para
  excluir. O mesmo botão não muda de cor entre criar e editar. Exceção (22/12/2026): na **Fila de revisão** o mesmo botão se repete em cada linha, então ali ele nasce neutro e só o principal da
  linha em foco fica azul (`pendencias.js`). `tests/test_cor_do_botao.py` trava: o cinza claro nunca é `type="submit"`, e os seis botões que gravam
  (Gerar contrato, Salvar relatório, Abrir ordem de serviço, + Adicionar unidade, + Lançar custo, Gerar backup agora) ficam azuis.
- **Onde fica o Excluir**: o botão vermelho de apagar (ou inativar) o registro tem um lugar só por tipo de tela. Em **ficha** (tela de consulta: contrato, relatório, ordem de serviço,
  cliente) fica no **topo**, à direita, ao lado do Editar, dentro do cabeçalho da página. Em **formulário de editar** (cliente, conta a receber, equipamento, lançamento do caixa) fica no
  **fim do formulário**, à direita, na fileira do Salvar e depois dele (`btn-danger btn-canto-direito`), nunca no cabeçalho. Como um formulário não pode ficar dentro de outro, o botão envia
  o formulário vazio de baixo pelo atributo `form="..."` (o do lançamento do caixa troca o destino do próprio formulário com `formaction`). O "Excluir" pequeno de uma linha de tabela
  (telefone, unidade, custo, plano) fica na própria linha. `tests/test_lugar_do_excluir.py` trava; tela nova com Excluir tem de entrar numa das duas listas do teste.
- **Níveis dos títulos**: o título da tela é **h1**, o título de cada cartão é **h2** e o subtítulo de dentro de um cartão é **h3** (a agenda do Dashboard, o guia da Fila); nunca se pula
  um nível (antes os cartões eram h3 e o leitor de tela anunciava um nível que não existia). O tamanho e o peso vêm da classe (`.card h2`, `.agenda-bloco h3`…), não da etiqueta: um título
  fora de um cartão não tem o tamanho do cartão de graça e precisa de uma regra própria (como o `.rl-titulo` do Resumo de Locação). Um modelo que começa com `_` (ou um `{% macro %}`)
  que desenha um cartão começa no h2. `tests/test_hierarquia_de_titulos.py` recusa salto de nível e confere o CSS.
- **Palavras das telas**: uma palavra para cada ideia. O dinheiro que falta pagar ou receber é **"Pendente"** (na Inadimplência, "Saldo pendente"); **"em aberto"** fica só para contrato e
  ordem de serviço ("Ordens de serviço em aberto"), nunca como rótulo de situação de dinheiro nem em texto de script. Também valem "Situação" (nunca "Status"), "relatório" (dentro do
  contrato, nunca "movimentação") e "com o cliente" (nunca "em posse"). `tests/test_textos_do_sistema.py` trava e lê os modelos, o que está entre aspas dentro do Jinja, os textos
  montados no Python e os arquivos `.js` (um texto de dinheiro escrito num script também conta).
- **Nome da aba do navegador**: cada rota tem um `<title>` só dela (`{% block title %}` do modelo). Quando a mesma tela serve para dois casos (conta a receber e conta a pagar), o caso entra
  no nome ("Registrar recebimento" / "Registrar pagamento a fornecedor", "Editar conta a receber" / "Editar conta a pagar"); quando o título na tela é igual ao de outra rota (o relatório
  "Clientes" de Documentos e a lista de clientes), o modelo usa `titulo_da_aba` só para a aba ("Relatório de clientes") e deixa o título na tela, o cartão e os arquivos como estão.
  `tests/test_abertura_de_todas_as_telas.py` abre todas as telas e recusa dois nomes de aba iguais em rotas diferentes.
- **Tabelas**: toda tabela de **lista** fica dentro da caixa `.table-wrap` (`<div class="table-wrap">`, a caixa que rola de lado quando a tabela é mais larga que a tela, com piso de 560 px). As tabelas
  pequenas de **resumo** ficam fora de propósito, porque precisam encolher e não rolar: `.compacta` (rótulo e valor, ou barras) e `.tabela-igual-espacada` (o Valor contratado/calculado do
  relatório, que no celular vira cartões). Hoje são 8 nos modelos, listadas por modelo em `tests/test_tabelas_dentro_do_table_wrap.py`, que recusa uma tabela de lista solta e uma tabela
  de resumo nova num modelo que não está na lista. Confira uma tabela nova no celular a 320 px.
- **Régua de espaços em todos os arquivos de CSS**: `style.css`, `login.css` e `erro.css` usam só os tokens `--sp-1` a `--sp-6`; `documento-folha.css` (a folha da prévia do Resumo, que imita a
  página impressa, com medidas em pontos e cores de papel) é a única exceção, escrita no próprio arquivo. `tests/test_regua_de_espacamento.py` lê os quatro.
- **Guia de peças**: antes de criar ou mexer numa tela, abra **Configurações → Guia de peças** (`/config/pecas`): cada botão (com a cor de cada um), campo, etiqueta de situação, aviso,
  cartão, indicador e tabela do sistema, desenhado uma vez com as classes de verdade (o mesmo `style.css`, nos dois temas), mais a lista das peças `u-*`, as medidas da régua e as palavras das
  telas. Copie as classes dali em vez de escrever um estilo novo. A tela só mostra: nenhum botão faz nada e ela não lê nem grava dado. `tests/test_guia_de_pecas.py` a mantém honesta: toda classe
  citada tem de existir no CSS, toda peça `u-*` do CSS tem de estar explicada e as medidas escritas são as do `:root`. Peça nova no sistema? Acrescente a amostra ali.
- **Telefone e sugestões do navegador** (IDE-01 e IDE-02 da análise do frontend de 16/11/2026): todo campo de telefone (`telefone` e `empresa_telefone`) é `type="tel"`, para o celular abrir o teclado de
  números; o campo em `.tel-form` (a ficha do cliente) divide a linha como o de texto. O cadastro de cliente (novo e editar), o de fornecedor (novo e editar) e os dois formulários de telefone da ficha do
  cliente levam `autocomplete="off"` no `<form>`, e nenhum campo de dentro pede outro tipo de preenchimento (o CEP já não pede `postal-code`): sem isso o navegador pode oferecer, no cadastro de um cliente,
  o endereço e o telefone salvos de quem usa o PC. Dados da empresa (Configurações) ficam de fora de propósito: são os dados do próprio dono. `tests/test_teclado_e_sugestoes_dos_campos.py` trava as duas regras.
- **Cursor pronto no primeiro campo** (IDE-03 da análise do frontend de 16/11/2026): as telas de **Novo** que o dono escolheu (cliente, fornecedor, equipamento, ordem de serviço e plano preventivo)
  abrem com o cursor no primeiro campo. O campo leva `data-foco-inicial` e o `base.js` faz o `focus()`, **só quando há mouse** (`(pointer: fine) and (hover: hover)`): no celular o teclado da tela
  abriria junto e cobriria o formulário. As telas de **Editar** não levam o atributo, e o quadro Nova conta do Financeiro também não (fica no meio da tela e faria a página pular). Tela de cadastro
  nova? Ponha `data-foco-inicial` no primeiro campo (um só por tela). `tests/test_foco_no_primeiro_campo.py` trava a lista de telas, o "um só por tela" e o comportamento do script.
- **Tela que muda com uma escolha chega do servidor já no estado certo** (VEL-01 da análise do frontend de 16/11/2026): no Novo e no Editar relatório, o tipo escolhido decide quais blocos aparecem
  (término previsto, equipamentos novos, motivo, assistência, a caixa "voltou com defeito") e quais colunas a tabela ganha (`tipo-remessa`, `tipo-troca`). Antes o servidor entregava sempre o estado
  de "devolução" e o script reorganizava depois de a tela aparecer: um salto de layout de 0,174 (o limite bom é 0,1); como o primeiro tipo da lista é a Remessa, abrir sem escolher o tipo já empurrava a
  tabela 85 px para baixo. Agora o modelo (`locacoes_relatorio_novo.html`) usa o tipo escolhido (`eh_remessa`, `eh_troca`, `eh_assistencia`) para entregar cada bloco no estado certo, e o script
  (`atualizarBlocos`) repete a mesma regra quando o tipo muda e ao abrir (o navegador devolve o tipo marcado ao voltar para a tela). Tela nova com blocos que dependem de uma escolha? Faça o mesmo: o
  estado inicial vem do servidor, o script só troca. `tests/test_relatorio_sem_pulo.py` abre a tela em cada tipo e confere o servidor contra a regra escrita e contra o que o script faz.
- **Todo aviso tem papel** (ACE-01 da análise do frontend de 16/11/2026): todo `.flash` leva o papel que o leitor de tela anuncia, `role="alert"` no vermelho (`.flash.danger`, lido na hora) e `role="status"` nos
  outros (lido com calma); sem isso quem não enxerga a tela não fica sabendo que salvou nem que deu erro. O aviso que o servidor monta depois de uma ação (`base.html`) escolhe o papel pelo tipo; dois
  avisos já eram `role="alert"` por escolha (o relógio do computador errado e a queda do sistema sem aviso) e seguem assim. Aviso novo? Escreva o `role` na própria tag (o Guia de peças mostra os três).
  Nenhum script monta aviso hoje; se um passar a montar, tem de dar o papel. `tests/test_avisos_com_papel.py` confere os modelos, as telas e o que o servidor monta, e o teste que abre todas as telas
  também confere "todo aviso tem papel" em cada uma (a conferência está em `tests/ajuda_avisos.py`).
- **Todo campo e botão tem nome** (ACE-02 da análise do frontend de 16/11/2026): o leitor de tela lê o nome de cada campo e de cada botão. O nome vem de um `<label>` (com `for`, em volta do campo, ou o
  rótulo de um `.field` com um campo só, que o `base.js` liga sozinho), de um `aria-label` ou de um `aria-labelledby`; um botão pode ter texto. O texto de exemplo (`placeholder`) e o de passar o mouse
  (`title`) NÃO valem como nome: o exemplo some quando se começa a digitar e o `title` só aparece para quem usa o mouse. Campo sem rótulo à vista (uma linha de tabela, um botão só com ícone) leva `aria-label`.
  Cuidado com o campo que um script refaz: o `montarCampoPatrimonio` (`patrimonio.js`) troca o campo de Nº de patrimônio da troca, do Novo contrato e da remessa por outro (a lista das unidades do equipamento
  escolhido) e agora passa adiante o `id` (que o rótulo liga) e os `aria-*` do original; quem criar um script assim tem de fazer o mesmo. `tests/test_campos_com_nome.py` e `tests/ajuda_nomes.py`
  conferem cada arquivo de tela e cada tela montada (o teste que abre todas as telas também); o `montarCampoPatrimonio` é rodado no Node.
- **Toda tabela tem cabeçalho** (ACE-04 da análise do frontend de 16/11/2026): sem célula de cabeçalho o leitor de tela lê os valores sem dizer a que se referem. A tabela de lista leva o `<thead>`; a tabelinha
  de "rótulo e valor" (a `.compacta`, os totais do contrato, a conta do pagamento, os cartões do Dashboard, os indicadores, a ordem de serviço) leva `<th scope="row">` na primeira célula de cada linha, e o CSS
  (`tbody th[scope="row"]`, na tela, no celular e no papel) dá a ela a aparência de uma célula comum. A única exceção é a tabela que só mostra a mensagem de lista vazia (uma célula `.table-empty`).
  Tabela nova? Faça o mesmo. `tests/test_tabelas_com_cabecalho.py` e `tests/ajuda_tabelas.py` conferem cada arquivo de tela e cada tela montada (o teste que abre todas as telas também).
- **Caixinha de marcar e bolinha de escolha** (ACE-05 da análise do frontend de 16/11/2026): têm 18 px (eram os 13 px do navegador, pequenos para o dedo) e a cor azul da marca, por uma regra só no `style.css`:
  `input[type=checkbox], input[type=radio]{width:18px; height:18px; margin-top:0; margin-bottom:0; vertical-align:middle; accent-color:var(--navy);}` (sem as margens de cima e de baixo e com o `vertical-align`,
  a caixa de 18 px cresceria a linha dos títulos da Fila em 5 px). Ela vem DEPOIS de `.checkbox-row input{width:auto}`, que também mira o input (senão as caixinhas dos `.checkbox-row` ficavam com 13 px). A cor é a `--navy`, e não a `--navy-solid` dos botões, porque no tema escuro o azul dos botões dá 2,95:1 contra o cartão (uma figura precisa de 3:1). Não escreva o tamanho
  de uma caixinha na tela. `tests/test_caixas_de_marcar.py` confere a regra, a ordem, o contraste nos dois temas e que nenhuma tela escreve o tamanho.
- **Cliente com tipo, CPF/CNPJ e endereço obrigatórios** (pedido do dono, 19/11/2026): a rota `/clientes/novo` recusa (frase simples, nada gravado) o cliente sem tipo (PF ou PJ), sem CPF/CNPJ ou sem
  endereço, e a tela marca os três com `required` e a palavra "obrigatório"; a rota de editar usa a mesma função, `validar_dados_obrigatorios_do_cliente` (`app/validacao.py`), mas só exige o que o cliente
  JÁ TEM (não apaga o gravado, nem volta o tipo para "não informado"): muitos clientes antigos da planilha não têm um dos três, e exigir tudo na edição travaria até um apelido. O modelo
  decide pelas mesmas condições (`exige_tipo`, `exige_documento`, `exige_endereco`). Teste que cria cliente pela rota ou pela função tem de mandar os três: `tests/ajuda_cliente.py` (`dados_do_cliente`,
  `cpf_de_teste`). `tests/test_cliente_com_dados_obrigatorios.py` trava a regra, a tela e as duas rotas.
- **Etiqueta no alto contraste do Windows** (ACE-06 da análise do frontend de 16/11/2026): com o alto contraste ligado (`forced-colors: active`) o navegador tira o fundo colorido da `.pill`, e sem borda a
  etiqueta virava texto solto. Só nesse modo ela ganha `border:1px solid CanvasText` (`@media (forced-colors: active){ .pill{...} }`, no `style.css`); a borda NÃO fica sempre ligada porque faria as mais de 2.400
  etiquetas crescerem 2 px (26 px → 28 px) no uso normal. Etiqueta nova usa a classe `pill` (as cores `pill-ok`, `pill-warn`... sozinhas não valem). Dá para ver o efeito no Edge com
  `msedge --headless=new --force-high-contrast --screenshot=...`. `tests/test_etiquetas_no_alto_contraste.py` confere a regra, e `tests/ajuda_etiquetas.py` (chamado pelo teste que abre todas as telas) confere que nenhuma tela montada usa só a cor.
- **Cores**: azul-marinho (`--navy`, `--brand-navy`) é a principal e cinza claro (`--secundaria`) a secundária. O cinza é só fundo (botão `.btn-accent` e selo do menu, sempre com texto azul-marinho) e
  detalhe sobre o azul da barra lateral; foco, aba ativa, barras e totais são azul-marinho (`--foco`). As cores de situação (verde, amarelo, vermelho) não mudam.
- **Contrastes que o dono decidiu manter** (ACE-07; não reabrir): links azuis do tema escuro (`--navy` `#4C6FE5`): **de 3,47 a 4,28** sobre o fundo, o cartão e o cinza das divisões; a setinha entre as etapas da ordem de serviço (`.os-seta`, uma
  figura, 3:1 basta): **3,77** no claro. O dono decidiu manter todos (nas auditorias de 12 e 13/10/2026 e de novo na análise de 16/11/2026); o
  `tests/test_contrastes_decididos.py` não deixa o número piorar e lista aqui o que é exceção de propósito, para a conta das auditorias fechar.
- **`title` é só reforço, nunca o único lugar de um texto** (ACE-08 da análise do frontend de 16/11/2026): o atributo `title` só aparece ao passar o mouse; no toque e no teclado não aparece. Dos 20 que havia nos
  modelos (919 repetidos nas telas, a maior parte nos botões das 304 linhas da Fila de revisão): campo de formulário não leva `title` (a dica vai no `?`: o valor e a data da devolução ao cliente, na ficha do
  contrato); a explicação da **Cortesia** e do **Em uso (N)** da lista de equipamentos está no `?` da linha "Em dúvida sobre a Situação?" acima das tabelas (o `?` NÃO fica dentro do cabeçalho da tabela: o `.table-wrap` tem rolagem e cortaria a dica; medido no navegador); os botões da **Fila de revisão** continuam com a dica do mouse, mas as frases saem de
  UMA fonte (`textos_dos_botoes`, no alto de `pendencias.html`) e a MESMA lista aparece no `?` "O que cada botão faz" do alto da Fila. Ficaram só os que repetem o texto da tela (links "Ordens de serviço em aberto...",
  "Ver as contas vencidas...") e os dois lápis de corrigir o número e a data do contrato, que têm `aria-label`. `tests/test_dicas_so_ao_passar_o_mouse.py` trava: nenhum campo com `title`, o limite de `title`
  por tela e a legenda da Fila com todas as frases.
- **HTML equilibrado em toda tela** (COD-02 da análise do frontend de 16/11/2026): em 12/11/2026 um `</div>` faltando no cabeçalho da Fila deixou o resto da tela dentro dele, e nenhum teste de conteúdo viu.
  A leitura tag por tag (`tests/ajuda_html.py`, função `problemas_de_estrutura`) agora roda em CADA tela que o `tests/test_abertura_de_todas_as_telas.py` abre, lendo a página inteira (menu, conteúdo e rodapé):
  acusa tag sem par, `</tag>` a mais, formulário dentro de formulário (o navegador ignora o de dentro, e o botão de salvar some) e cabeçalho de página com o resto da tela dentro. O identificador repetido já era
  conferido na mesma passada. Tela nova entra na lista `TELAS` desse teste e ganha a trava sozinha. Fica de fora a largura da página (rolar de lado), que só um navegador de verdade mede.
  `tests/test_html_equilibrado_em_todas_as_telas.py` prova que o leitor acusa cada defeito e que a trava está ligada.
- **A confirmação de apagar vale no servidor** (COD-05 da análise do frontend de 16/11/2026): a pergunta "Confirma...?" só existia no JavaScript (`data-confirma`, em `base.js`); sem o script o botão
  gravava direto. Agora toda rota POST que termina em `/excluir`, `/cancelar` ou `/desfazer` (14 rotas) e o cancelamento da OS (a troca de situação para "cancelada") só agem se o pedido trouxer
  `confirmado=1` (`app/confirmacao.py`: `dependencies=[Depends(exigir_confirmacao)]` no decorador, ou `conferir_confirmacao(confirmado)` dentro da rota). Quem põe o campo é o `base.js`, DEPOIS do sim na
  janela; um clique sem script chega sem o campo e o servidor volta para a tela de onde veio com o aviso "a ação não foi confirmada", sem fazer nada (o campo não é segurança contra quem manda o pedido
  à mão: é a pergunta que um defeito do navegador não pode pular). Rota nova que apaga: ponha a exigência e o `data-confirma` no formulário (sem a pergunta o botão ficaria sem saída). Nos testes o
  `_pedido` de `tests/ajuda_servidor.py` já manda `confirmado=1` nessas rotas, como a pessoa que respondeu OK; `{"confirmado": ""}` prova a recusa. `tests/test_confirmacao_no_servidor.py` trava as
  rotas, a recusa em cada uma, o efeito com dados de verdade e a pergunta em todo botão (nos modelos e em cada tela montada, `tests/ajuda_confirmacao.py`).
- **Os scripts das telas têm teste do que fazem** (COD-04 da análise do frontend de 16/11/2026): 12 dos 27 scripts de `app/static/js/` não tinham teste, e uma mudança num deles quebrava sem ninguém ver (as
  telas abriam sem erro no console, mas o clique não era conferido). O "navegador de mentira" (`tests/ajuda_navegador.js`, no Node, com a ponte `tests/ajuda_navegador.py`) lê o HTML de verdade que o servidor
  monta (as peças e os dados), roda nele os `.js` que a tela carrega e conduz uma pessoa de mentira: `nav.clicar`, `nav.digitar`, `nav.escolher`, `nav.tecla`, `nav.passarMouse`, `await nav.avancar(ms)` (tempo
  virtual). O que o script fez fica registrado (`nav.envios`, `nav.navegacoes`, `nav.confirmacoes`, `nav.alertas`, `nav.pedidos` do `fetch`, `nav.erros`). Sem Node o teste é pulado (o sistema não precisa do Node).
  `tests/test_scripts_das_telas.py` cobre os 15 comportamentos: Novo contrato (item entra e sai), Novo relatório (o tipo e a prévia da cobrança), busca de cliente no Financeiro, lista de unidades da ordem de
  serviço, confirmação antes de excluir, menu do celular, dica "?", menu de exportar, troca de tema, aviso de documento repetido, rodinha no campo de dinheiro, atalhos da Fila, lugar depois da ação e busca do
  menu. Limites (não é um navegador de verdade): não desenha nada, o CSS não existe (esconder por classe se diz com `nav.ocultar(seletor)`), só valida campo obrigatório, mínimo e máximo de número e o que o
  script marca como inválido, e o tempo é virtual. Script novo ou mudado: leia a tela com `rodar_na_tela(html, cenario)` e escreva o que a pessoa faz e o que deve acontecer (o cenário roda fora da página: `setTimeout`, `Date` e `FormData`
  da PÁGINA são `window.setTimeout`, `window.Date` e `window.FormData`).
- **Voltar depois de Sair não mostra a tela guardada** (COD-06 da análise do frontend de 16/11/2026): depois de clicar em Sair, o botão Voltar do navegador mostrava a última tela, com os dados
  (a cópia que o navegador guarda; abrir o endereço de novo já pedia a senha). O sistema continua SEM `Cache-Control: no-store` nas telas: foi decisão do dono na auditoria de segurança de outubro, para
  o Voltar seguir como sempre, com o que foi digitado (`tests/test_seguranca_parte1.py` trava isso). Em vez de `no-store` (que o dono recusou, e que faria o Voltar perder o que foi digitado pela metade),
  o `base.js` age só quando a tela volta do histórico (`pageshow` com `persisted`, ou `performance` com tipo de navegação `back_forward`): esconde a tela na hora (`visibility`), pergunta ao servidor em
  `/relogio.json` (que exige login) com `redirect: 'manual'` e, se o servidor mandou para o login, recarrega com `location.reload()` (o servidor leva ao login) e a tela fica escondida; se a pessoa
  continua logada, a tela reaparece como estava. Sem resposta em 3 s ou com a rede caída a tela reaparece (o servidor continua exigindo o login em qualquer pedido). Nunca age na tela de login nem em
  recarregar ou abrir de novo. Escolha do dono em 20/11/2026 entre três opções (esta, `no-store`, ou deixar como estava). `tests/test_scripts_das_telas.py` (classe `TestVoltarDepoisDeSair`) cobre cada caso.
- **Limite de tamanho nos campos de texto** (COD-08 da análise do frontend de 16/11/2026): antes só inscrição, CEP e UF do cliente tinham `maxlength`; um nome de 400 letras era aceito no campo e
  recusado pelo servidor depois de enviar. Agora todo campo de texto cujo servidor limita o tamanho (README 9.1: 120, 200, 500, 40, 30, 150 e 254) leva `maxlength="{{ limite_do_campo('nome-do-campo') }}"`;
  o número vem de UMA tabela, `LIMITE_POR_CAMPO` em `app/validacao.py` (por `name` do campo, com as mesmas constantes que as rotas usam: `LIMITE_NOME`, `LIMITE_ENDERECO`, `LIMITE_MOTIVO`,
  `LIMITE_OBSERVACOES`, `LIMITE_CODIGO`, `LIMITE_CONTATO`). Campo de texto novo: ponha o nome na tabela se o servidor limita o tamanho, ou justifique em `EXCECOES` de
  `tests/test_limite_dos_campos.py` se não limita (busca, documento, e-mail, telefone...); sem uma das duas coisas o teste falha. Um cadastro antigo com texto maior que o limite abre sem ser cortado
  (o navegador só barra o que a pessoa digita) e o servidor continua recusando ao salvar, como antes. O navegador CORTA em silêncio o texto colado que passa do `maxlength` e o sistema nunca corta sem
  avisar: por isso o `base.js` mostra, embaixo do campo, "O texto colado passa do limite deste campo (N caracteres): X ficaram de fora" (sai na próxima tecla). O campo de patrimônio que o script
  refaz leva o limite junto (`montarCampoPatrimonio`, que o guarda em `data-limite` quando vira lista de unidades). `tests/ajuda_limites.py` confere cada tela montada no teste que abre todas as telas;
  `tests/test_limite_dos_campos.py` confere a tabela com o código das rotas e com pedidos de verdade (um caractere a mais é recusado, o limite exato passa).

### Rodando em modo de desenvolvimento

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-lock.txt
.venv\Scripts\python run.py
```

`requirements.txt` lista só as peças principais (para ler: fastapi, starlette, uvicorn, jinja2, python-multipart, openpyxl — o Excel e a importação por planilha — e reportlab — o PDF);
`requirements-lock.txt` tem **todas**, com a versão exata (inclusive as que o reportlab puxa: pillow e charset_normalizer), e é o que vale para instalar. Ao atualizar uma peça,
mude as duas listas e rode a suíte inteira e o retrato (seção abaixo) antes de subir.
**Trocar as bibliotecas sem parar o sistema por muito tempo** (foi assim em 06/10/2026, fastapi 0.133 → 0.142, starlette 1.0 → 1.7, uvicorn 0.34 → 0.54): crie um ambiente novo ao lado
(`python -m venv .venv_nova` e `.venv_nova\Scripts\python -m pip install -r requirements-lock.txt`), prove com ele (suíte inteira, retrato com `--python-depois` apontando para o
`python.exe` do ambiente novo, e o roteiro de requisições malformadas, `python tools/retrato/fuzz.py --codigo . --saida ARQUIVO.json` rodado com o python de cada ambiente e depois `--comparar ANTES DEPOIS`) e só então, de uma vez: feche o sistema, renomeie `.venv` para `.venv_anterior` e `.venv_nova`
para `.venv`, e abra de novo. Se algo der errado, o caminho de volta é renomear de volta (o `.venv_anterior` fica guardado alguns dias).
**Trocar a versão do Python** é o mesmo caminho, criando o `.venv_nova` com o `python.exe` novo (foi assim em 21/12/2026: Python 3.12.10 → 3.15.3, junto com fastapi 0.142 → 0.168,
starlette 1.7 → 1.11 e uvicorn 0.54 → 0.58, porque o pydantic_core antigo não tem versão para o 3.15). O Python antigo fica instalado enquanto o `.venv_anterior` existir: é dele
que o ambiente antigo depende. Rode os roteiros de requisições malformadas um de cada vez e com alguns minutos entre eles: cada um abre mais de 5 mil conexões e o Windows só tem
16 mil portas, que ficam presas 2 minutos depois de usadas (pedido sem resposta aparece como status 0 na comparação). O Dependabot (`.github/dependabot.yml`) abre toda segunda
um pedido no GitHub com as versões novas das peças; trate esse pedido como qualquer troca de biblioteca (ambiente novo, suíte, retrato e roteiro) antes de aceitar.
**Não use `app.routes` para listar as rotas**:
a partir do FastAPI 0.142 o `include_router` guarda um `_IncludedRouter` e `app.routes` mostra quase nada; use `rotas_planas` (`tools/retrato/ajuda.py`, ou `tests/ajuda_rotas.py` nos testes). `run.py` aceita `--sem-navegador` (não abre o navegador) e a variável de ambiente
`LOCACAO_PORTA` troca a porta (padrão 8740); `LOCACAO_DADOS` aponta outra pasta de dados (é o que os testes usam).

### Registros (logs), saúde e versão

| O que | Onde | Para quê |
|---|---|---|
| `app.log` | `data/logs/` | erros inesperados e pedidos recusados; rodízio de 2 MB × 20 (até uns 40 MB; depois saem os mais antigos) |
| `atividade.log` | `data/logs/` | as ações sensíveis (`[ATIVIDADE]`) que a tela Atividade mostra; **nunca apaga nada** (cerca de 1 MB a cada 6 mil ações). Na primeira abertura depois de 29/12/2026 recebeu o que ainda estava nos `app.log` |
| `acesso.log` | `data/logs/` | uma linha por pedido: quando, método, endereço **sem a busca**, resposta, quem, quanto demorou (ms) e de que computador; nunca o que foi digitado; rodízio de 1 MB × 50 (até uns 50 MB, perto de 500 mil pedidos; depois saem os mais antigos) |
| `servidor.log` | `data/logs/` | início, queda e encerramento do servidor (e o motivo, com o erro completo), mais o que o `Iniciar Sistema de Locacao.bat` viu; rodízio de 1 MB × 3. Ao abrir, diz se o sistema anterior "parou SEM AVISO" e a hora da última batida de vida; janela fechada, saída do Windows e desligamento também ficam anotados |
| `vivo.json` | `data/logs/` | a "batida de vida": a cada minuto o sistema regrava este arquivinho (processo, hora e estado: `rodando` ou `encerrado: <motivo>`). Não cresce. É com ele que a próxima abertura descobre quando o sistema anterior sumiu |
| `/saude` | endereço do sistema | abre **sem login** e devolve só `{"ok": true, "sistema": "locacao", "versao": "…"}`; é a única rota (além do login e dos arquivos estáticos) sem login e não mostra dado nenhum |
| Versão | Configurações (rodapé) e `/saude` | código curto do último commit do Git e a data; quem instalou por ZIP vê "instalação sem Git" |

Códigos de saída do `run.py` (o `Iniciar Sistema de Locacao.bat` decide com eles): `0` encerrado de propósito (não repete), `10` o sistema já estava aberto (só abre o navegador;
não repete), `2` o servidor parou sozinho e `4` falhou logo ao iniciar (o `.bat` abre de novo; **3 falhas seguidas, em menos de 30 segundos cada, e ele desiste**). Matar só
o processo do Python também faz o `.bat` abrir o sistema de novo, o que serve para reiniciar depois de uma atualização do código.

### Rodando os testes e vendo a cobertura

```
python tests/rodar_tudo.py
```

Roda **toda** a suíte de testes (mais de 4.900) e imprime o relatório: quantos testes rodaram,
quantos falharam e a **cobertura** — quanto do código do sistema (`app/`) os testes realmente
executam, a lista das telas e ações que nenhum teste executa e as funções sem teste. Não precisa
instalar nada. Opções úteis:

- `python tests/rodar_tudo.py --detalhe` — lista também os arquivos e as funções sem teste;
- `python tests/rodar_tudo.py --faltam locacoes` — mostra, linha a linha, o que nenhum teste
  executa nos arquivos cujo nome contém "locacoes";
- `python tests/rodar_tudo.py --minimo 95` — sai com erro se a cobertura ficar abaixo de 95%
  (para quem quiser barrar uma queda);
- `python tests/rodar_tudo.py --sem-cobertura` — só os testes (mais rápido);
- `python tests/rodar_tudo.py agenda envio` — só os arquivos de teste cujo nome contém esses textos.

**Os testes nunca tocam o banco real.** O corredor aponta os dados do sistema para uma pasta
temporária (variável de ambiente `LOCACAO_DADOS`) antes de importar qualquer coisa — importar o
sistema cria o banco e faz backup, e isso acontece na pasta temporária, nunca em `data\`. O mesmo vale
para `python -m unittest tests.test_alguma_coisa`. Para um arquivo de teste isolado, rode da pasta do
sistema com esse formato (e não `unittest discover`).

Duas travas da suíte merecem atenção: **toda tela (rota GET) nova precisa de uma linha em
`TELAS`, no arquivo `tests/test_abertura_de_todas_as_telas.py`** (senão o teste falha, de propósito:
cada tela precisa ser aberta pelos testes), e todo cadastro de teste novo deve usar
`tests/ajuda_dados_completos.py`, que monta um exemplo de cada coisa pelas próprias rotas.

### Retrato do comportamento (provar que uma refatoração não mudou nada)

Antes de mexer no código **sem querer mudar o que o sistema faz** (dividir um arquivo grande, juntar regras repetidas), tire o "retrato" do sistema antes e
depois e compare. A ferramenta está em `tools/retrato/` e guarda, para cada código:

- as **rotas** (método, endereço, função e os campos que cada uma recebe) e os **nomes públicos** de todos os módulos (funções, classes, constantes e suas assinaturas);
- o **HTML de todas as telas** de consulta (mais de 400, com ordenações, filtros, buscas e endereços que não existem), abertas sobre uma **cópia** do banco real e sobre
  uma "semente" com contratos do sistema novo, e o resumo dos arquivos estáticos (CSS, JS, fontes, imagens);
- **700 cenários de cobrança** (contratos gerados e depois mexidos por devoluções, remessas, trocas e assistências, com semente fixa): o que o sistema gravou em cada
  cenário, conferido também por um modelo independente da regra;
- com `--com-suite`, o resultado da suíte de testes e a cobertura.

O comando que compara dois códigos (um commit, branch ou etiqueta do Git, `.` para a pasta de trabalho atual, ou uma pasta):

```
python tools/retrato/antes_depois.py main . --banco-real data/locacao.db --com-suite
```

Ele usa os **mesmos dados** nos dois (uma cópia congelada do banco real, lida só para leitura pela API de backup do SQLite) e termina com **IGUAL** (código de saída 0)
ou com a lista do que mudou (código 1). Uma mudança que você quis aparece como diferença: confira que é só ela e diga que era esperada com `--ignorar-telas REGEX` (tela), `--esperar-nome REGEX` (nome público; `'^middlewares$'` para um middleware novo) `--ignorar-estaticos REGEX` (CSS/JS/imagem) ou `--ignorar-trecho REGEX` (um pedaço de HTML que mudou em muitas telas ao mesmo tempo, como um link novo no menu: ele é tirado dos dois lados antes de comparar, e qualquer outra diferença na mesma tela continua aparecendo). No Git Bash, um padrão que começa com `/` precisa de `MSYS_NO_PATHCONV=1` na frente do comando (senão o Git Bash o trata como caminho de arquivo). Para provar uma troca de biblioteca, `--python-depois CAMINHO_DO_PYTHON` roda o DEPOIS com outro ambiente (o `.venv`, por exemplo).
Leva uns 4 minutos sem a suíte (e uns 3 minutos a mais com ela). Nada toca o banco da empresa nem a produção: tudo roda numa pasta temporária.

Os retratos ficam em `data/retratos/` (o Git ignora `data/`) e **têm dados pessoais** (o HTML das telas do banco real): apague depois (`--limpar`). O teste
`tests/test_retrato.py` garante que o mesmo código dá o mesmo retrato duas vezes. Para comparar dois retratos já tirados: `python tools/retrato/comparar.py ANTES DEPOIS`.

### Publicando/atualizando no GitHub

Este projeto já está publicado em
[github.com/PedroAHB/sistema-locacao](https://github.com/PedroAHB/sistema-locacao). Quem quiser manter a sua própria
cópia pode usar o botão **Fork** do GitHub, ou subir o código para um repositório seu (o `.gitignore` deixa os
dados reais da empresa de fora — veja "Proteção dos dados no GitHub", abaixo):

```
git init
git add .
git commit -m "Versão inicial do sistema"
git branch -M main
git remote add origin <endereço-do-repositório-no-GitHub>
git push -u origin main
```

Substitua `<endereço-do-repositório-no-GitHub>` pelo endereço do repositório criado
em github.com (crie um repositório vazio lá antes).

Para enviar atualizações depois:

```
git add .
git commit -m "Descrição da alteração"
git push
```

### Atualizar o sistema pelo Git, reiniciar e voltar uma versão

Este é o jeito de quem mantém o sistema (a seção 7 do manual, com o ZIP, continua valendo para quem só usa). Na pasta do sistema, com o Git instalado:

1. **Faça um backup** (Configurações → Gerar backup agora) e, se mexeu em dados, confirme que a lista de backups tem um novo.
2. **Atualize o código:** `git pull` (ou, se estiver trabalhando numa cópia/branch, `git merge --ff-only <branch>`). O Git só traz o programa; a pasta `data` nunca entra.
3. **Rode os testes:** `python tests/rodar_tudo.py` (alguns minutos; tudo deve passar). Para uma refatoração, tire também o retrato antes e depois (seção anterior).
4. **Reinicie o sistema:** feche a janela preta do sistema e abra de novo pelo `Iniciar Sistema de Locacao.bat` (ou encerre só o processo do Python: o `.bat` abre de novo em segundos).
   As páginas (HTML) e o CSS entram no ar assim que o arquivo é salvo, mas qualquer mudança em arquivo `.py` só vale depois do reinício. Confira que voltou em
   `http://127.0.0.1:8740/saude` (deve mostrar `"ok": true` e a versão nova).

**Voltar uma versão** (se a nova deu problema): `git log --oneline` mostra as versões; `git revert --no-edit <código-da-versão-ruim>` cria uma versão nova que desfaz aquela
(sem apagar o histórico); reinicie como no passo 4. As mudanças de banco só **acrescentam** colunas e índices, então o código antigo continua abrindo o banco novo. Se os dados
chegaram a ser alterados de um jeito errado, restaure o backup feito no passo 1 (Configurações → Importar backup).

### Proteção dos dados no GitHub

A pasta `data/` (banco de dados real, backups) está no `.gitignore` e **nunca** é
enviada ao GitHub. O repositório contém apenas código-fonte, estrutura do banco de
dados (`schema.sql`), os testes e este manual — nenhuma informação real de cliente,
senha ou dado financeiro da empresa fica no histórico do GitHub.

O sistema tem login sem autocadastro: nasce com o usuário `admin`, e os outros são criados pelo `Criar Usuario.bat`, no computador do sistema. As senhas nunca ficam
em texto: só um hash com sal (PBKDF2) no banco de dados, que também fica de fora do GitHub. A
senha inicial do `admin` é definida pela variável de ambiente `LOCACAO_SENHA_ADMIN` ou, se ela não existir, gerada ao acaso e mostrada uma única vez na janela
preta na primeira execução — nada disso fica no repositório. As **sessões** (quem está logado) ficam no
banco, guardando só o hash do token: reiniciar o sistema não desconecta ninguém, e a cópia do
backup que sai do computador vai sem as senhas embaralhadas e sem as sessões (`copia_sem_senhas`, em `app/backup.py`). Cada pessoa troca a própria senha em **Minha conta** (mínimo de 8 caracteres, sem as mais fáceis de adivinhar; ao trocar, as outras
sessões da conta caem, a de quem trocou ganha um código novo, e o que estava em andamento com a senha antiga é recusado) e, se esquecer, o `Redefinir Senha.bat` define uma nova no computador do sistema; as duas ações ficam na tela Atividade e nenhuma senha vai para o endereço,
para os registros nem para o log. O repositório é **público**: antes de enviar uma mudança, confira com `git status`
que não vai nenhum arquivo com dado real (planilha de clientes, banco, backup, foto de tela), e nunca escreva
dado de cliente em código, teste ou comentário. `tests/test_seguranca_parte1.py` barra CPF e CNPJ com cara de verdadeiros.

### Dinheiro em centavos

O banco guarda os valores como número decimal, e o computador não representa 0,10 nem 0,20 exatamente
(0,1 + 0,2 dá 0,30000000000000004). Para nunca depender disso, **toda conta com dinheiro é feita em
centavos inteiros** (`app/dinheiro.py`): somas, preço por dia, saldo das contas, "pago ou parcial",
descontos. O resultado volta para reais já arredondado a 2 casas, do jeito que se arredonda dinheiro
(meio centavo sobe: 2,675 vira 2,68). Valores digitados com mais de 2 casas são arredondados na hora de
gravar, "nan" e "infinito" são recusados, e uma conta só fica "Paga" quando o pago cobre o valor **até o
centavo** (falta R$ 0,01 = Parcial). Na atualização, qualquer valor antigo que tenha sobrado com mais de
2 casas é arredondado uma única vez. As colunas continuam decimais (não foram trocadas por inteiros): a
exatidão vem da forma de calcular, não do tipo da coluna.

---

## 11. Licença

Este sistema é distribuído sob a **licença MIT** (texto completo no arquivo [LICENSE](LICENSE)), copyright (c) 2026 Pedro Augusto Hackner Bittencourt. Em resumo: qualquer pessoa ou empresa pode
usar, copiar, modificar, distribuir e vender o sistema, de graça, desde que mantenha esse aviso. Ele é entregue **como está, sem garantia**: quem usa é responsável por conferir os
resultados e por fazer os backups (seção [6](#6-backup--como-proteger-os-dados)).

A fonte **Inter** (`app/static/fonts/`) tem licença própria, a SIL Open Font License (arquivo `OFL-Inter.txt`).

## 12. Política de segurança

O combinado para quem usa e para quem cuida do sistema. Escrita em 30/12/2026; mude aqui quando uma regra mudar.

### Quem entra

- **Uma conta por pessoa**, e a senha não se empresta: é pelo nome da conta que a tela **Atividade** diz quem fez cada coisa. Cada pessoa nova ganha a própria conta pelo `Criar Usuario.bat`.
- A senha tem pelo menos 8 caracteres e não é a mesma do e-mail nem do banco (seção [3.4](#34-trocar-a-minha-senha-e-o-que-fazer-se-eu-esquecer)).
- O login vale **15 dias** em cada aparelho. Em aparelho que não é seu, clique em **"Sair"** ao terminar.
- Toda conta pode ver, mudar, excluir e baixar tudo. Por isso só tem conta quem trabalha com os contratos.
- Quando alguém deixa a empresa, ponha uma senha nova na conta dela com o `Redefinir Senha.bat` no mesmo dia e não a conte a ninguém: quem estava com a conta aberta é desconectado na hora.

### Onde o sistema funciona

- Só no computador onde está instalado e nos aparelhos da **mesma rede**. Nunca abra a porta do sistema no roteador nem o ponha na internet.
- Na rede, o endereço é `http://`, sem cifra. Use só no Wi-Fi da empresa, com senha, e deixe os visitantes em outra rede.
- O computador do sistema fica com o Windows e o antivírus em dia e com a tela bloqueada quando ninguém está usando.

### Os dados

- O sistema guarda nome, CPF ou CNPJ, endereço e telefones dos clientes, os contratos e o financeiro. Servem para alugar, entregar, cobrar e prestar contas, e não para outra coisa.
- A pasta `data/` nunca vai para o GitHub, para o e-mail nem para o WhatsApp. O mesmo vale para backup, planilha e PDF com dados de vários clientes.
- **Uma cópia fora do computador a cada 30 dias**, no máximo (o Dashboard avisa). Ela vai sem as senhas, mas **leva os dados dos clientes**: guarde o pendrive trancado (seção [6](#6-backup--como-proteger-os-dados)).
- Os registros da **Atividade** ficam guardados para sempre. Os outros registros, que são técnicos, têm tamanho máximo e apagam os mais antigos.

### As atualizações

- O GitHub avisa das falhas conhecidas nas bibliotecas, e toda semana propõe as versões novas. Nenhuma entra sem passar pelos testes (seção [10](#10-para-quem-for-mexer-no-código-parte-técnica)).

### Se algo der errado

| O que houve | O que fazer, nesta ordem |
|---|---|
| Alguém descobriu uma senha | 1. Troque a senha em **Minha conta** ou no `Redefinir Senha.bat`: os outros logins daquela conta caem. 2. Confira na **Atividade** o que foi feito com ela |
| Celular ou computador de alguém sumiu | Troque a senha da conta que estava aberta nele |
| O computador do sistema ou o pendrive sumiu | 1. Troque as senhas do sistema e as que estavam salvas no navegador. 2. Recupere os dados pela cópia de fora (`COMO RECUPERAR.txt`). 3. Anote o dia e quais dados havia nele e procure orientação sobre avisar os clientes e a ANPD: a LGPD pede esse aviso quando há risco para as pessoas, e o prazo é curto |
| Dados mudados ou apagados sem explicação | 1. Não apague nada. 2. Veja a **Atividade**. 3. Copie a pasta `data/` antes de restaurar um backup |
| Suspeita de vírus ou invasão no computador | 1. Tire-o da rede (cabo e Wi-Fi). 2. Não ligue nele o pendrive da cópia. 3. Chame quem cuida do sistema |
