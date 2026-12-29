// Calculadora: o contrato (linhas dos itens, valores, desconto, estoque, patrimônio e horímetro).
// (Antes ficava dentro de app/templates/calculadora.html; foi para um arquivo próprio na Fase 6.)
// os dados que o servidor monta para esta tela ficam no bloco "dados-da-pagina", no HTML
const DADOS_DA_PAGINA = JSON.parse(document.getElementById("dados-da-pagina").textContent);
const EQUIPAMENTOS = DADOS_DA_PAGINA.equipamentos;
const ITENS_EXISTENTES = DADOS_DA_PAGINA.itensExistentes;
const PARADOS = DADOS_DA_PAGINA.parados;  // patrimônio -> OS de manutenção em aberto
const UNIDADES = DADOS_DA_PAGINA.unidades;  // equipamento -> unidades (patrimônios), com quem está livre
const ACESSORIOS = DADOS_DA_PAGINA.acessorios;  // acessórios (preço único) que o catálogo oferece: {id, nome, preco, inativo}
const ACESSORIOS_EXISTENTES = DADOS_DA_PAGINA.acessoriosExistentes;  // linhas de acessório já gravadas no contrato (só ao editar)
// (unidadesDe, moeda e calcularValor estão em calculo.js, que a Calculadora e o novo relatório usam)

const VALOR_ATUAL = DADOS_DA_PAGINA.valorAtual;  // valor do contrato hoje (só ao editar)
const DESCONTO_ALTO = DADOS_DA_PAGINA.descontoAlto;  // % do valor dos itens a partir da qual o desconto pede confirmação
const DEVOLUCOES_COBRADAS = DADOS_DA_PAGINA.devolucoesCobradas;  // devoluções já lançadas (a cobrança delas depende do início)
const INICIO_ATUAL = DADOS_DA_PAGINA.inicioAtual.slice(0, 16);
const LIMITE_INICIO = DADOS_DA_PAGINA.limiteInicio;  // último dia que o início do contrato pode ter sem pedir confirmação (o servidor diz qual é)
const DESCONTO_ATUAL = DADOS_DA_PAGINA.descontoAtual;  // desconto já gravado (só ao editar)
let ULTIMO = {subtotal: 0, acessorios: 0, desconto: 0, acrescimo: 0, frete: 0, total: 0};

// situação dos valores: negativo/total abaixo de zero nunca passam; desconto alto pede confirmação ao salvar
function situacaoDosValores(){
  const v = ULTIMO;
  if(v.desconto < 0 || v.acrescimo < 0 || v.frete < 0)
    return {grave: true, texto: "Desconto, acréscimo e frete não podem ser negativos."};
  if(v.total < 0)
    return {grave: true, texto: `O desconto (${moeda(v.desconto)}) é maior que o valor do contrato — o total ficaria negativo (${moeda(v.total)}). Confira o desconto.`};
  const mudou = DESCONTO_ATUAL === null || Math.abs(v.desconto - DESCONTO_ATUAL) >= 0.005;
  const base = v.subtotal + v.acessorios;
  if(v.desconto > 0 && base > 0 && mudou && v.desconto / base * 100 >= DESCONTO_ALTO){
    const pct = Math.round(v.desconto / base * 100);
    return {grave: false, alto: true, pct, texto: `Desconto de ${pct}% do valor dos itens — será pedida uma confirmação ao salvar.`};
  }
  return null;
}
function mostrarAvisoValores(){
  const s = situacaoDosValores(), caixa = document.getElementById("aviso-valores");
  caixa.style.display = s ? "" : "none";
  if(!s) return;
  caixa.textContent = s.texto;
  caixa.style.color = s.grave ? "var(--bad-fg)" : "var(--warn-fg)";
  caixa.style.background = s.grave ? "var(--bad-bg)" : "var(--warn-bg)";
}
const NOMES_PERIODO = {diaria:"Diária", semana:"Semana", quinzena:"Quinzena", mes:"Mês"};

// mostra o horímetro da unidade escolhida (Nº de controle), quando ela tiver o controle ligado
function atualizarHorimetro(linha, equipId){
  const campo = linha.querySelector(".l-horimetro");
  if(!campo) return;
  const numero = (linha.querySelector(".l-controle").value || "").trim();
  const unidade = numero ? unidadesDe(equipId).find(u => u.patrimonio === numero) : null;
  if(unidade && unidade.horimetro_ativo){
    // o número da unidade foi digitado: entra como texto (textContent), nunca como HTML
    const negrito = document.createElement("b");
    negrito.textContent = numero;
    const valor = document.createElement("span");
    valor.className = "l-horimetro-valor";
    const lido = unidade.horimetro_atual != null;
    valor.textContent = lido ? `${unidade.horimetro_atual.toLocaleString("pt-BR", {minimumFractionDigits:1})} h` : "sem leitura ainda";
    campo.replaceChildren(lido ? "Horímetro atual da unidade " : "Horímetro da unidade ", negrito, ": ", valor);
    campo.style.display = "flex";
  } else {
    campo.style.display = "none";
  }
}

// valor de uma linha: item já existente com o mesmo equipamento e período mantém o preço combinado
// no contrato (valor_unitario gravado); linha nova ou alterada usa o catálogo de hoje
function valorDaLinha(linha, equip, qtd, periodo){
  const orig = linha._orig;
  const catalogo = calcularValor(equip, qtd, periodo);
  if(orig && orig.valor_unitario != null && equip && orig.equipamento_id === equip.id && orig.periodo === periodo){
    let valor;
    if(qtd === orig.quantidade && orig.valor_calculado != null){
      valor = orig.valor_calculado;
    } else {
      const travado = {tipo_precificacao: equip.tipo_precificacao};
      travado["preco_" + periodo] = orig.valor_unitario;
      valor = calcularValor(travado, qtd, periodo);
    }
    const nota = Math.abs(valor - catalogo) >= 0.01
      ? `Preço combinado no contrato mantido (${moeda(valor)}). O catálogo hoje daria ${moeda(catalogo)}.` : "";
    return {valor, nota};
  }
  return {valor: catalogo, nota: orig ? "Equipamento ou período alterado: vale o preço do catálogo de hoje." : ""};
}

function recalcular(){
  let subtotal = 0;
  let excedeuEstoque = false;
  // soma a quantidade pedida de cada equipamento em todas as linhas deste formulário
  // (o cliente pode pedir o mesmo item em duas linhas com períodos diferentes)
  const qtdPorEquip = {};
  document.querySelectorAll("#linhas .calc-line").forEach(linha => {
    const equipId = parseInt(linha.querySelector(".l-equip").value);
    const qtd = linha.dataset.protegido ? (linha._orig.contratado || 0) : (parseInt(linha.querySelector(".l-qtd").value) || 0);
    qtdPorEquip[equipId] = (qtdPorEquip[equipId] || 0) + qtd;
  });
  document.querySelectorAll("#linhas .calc-line").forEach(linha => {
    if(linha.dataset.protegido){  // item com movimentação: valor gravado, só leitura
      const fixo = linha._orig.valor_calculado || 0;
      // item entregue por remessa (quantidade 0 na linha) ou que entrou numa troca: o valor nasce na devolução
      linha.querySelector(".l-valor").value = (fixo === 0 && (linha._orig.quantidade === 0 || linha._orig.troca_relatorio_id)) ? "—" : moeda(fixo);
      subtotal += fixo;
      atualizarHorimetro(linha, linha._orig.equipamento_id);
      return;
    }
    const equipId = parseInt(linha.querySelector(".l-equip").value);
    const equip = EQUIPAMENTOS.find(e => e.id === equipId);
    atualizarHorimetro(linha, equipId);
    const qtd = parseInt(linha.querySelector(".l-qtd").value) || 0;
    const periodo = linha.querySelector(".l-periodo").value;
    const {valor, nota} = valorDaLinha(linha, equip, qtd, periodo);
    linha.querySelector(".l-valor").value = moeda(valor);
    subtotal += valor;
    const campoNota = linha.querySelector(".l-nota");
    if(campoNota){ campoNota.style.display = nota ? "" : "none"; campoNota.textContent = nota; }

    // aviso de disponibilidade — só aparece para itens com quantidade total
    // cadastrada no catálogo; nunca bloqueia o envio, é só um alerta visual
    const aviso = linha.querySelector(".l-aviso");
    if(aviso){
      let texto = "";
      const numero = (linha.querySelector(".l-controle").value || "").trim();
      if(numero && PARADOS[numero]){
        texto = `A unidade "${numero}" está em manutenção (${PARADOS[numero]}) e não pode ser alugada agora.`;
      } else if(equip && equip.bloqueado_manutencao){
        texto = `"${equip.nome}" está em manutenção e não está disponível para novos contratos.`;
      } else if(equip && equip.quantidade_total_efetiva != null){
        const parado = equip.em_manutencao || 0;
        const disponivel = equip.quantidade_total_efetiva - (equip.em_uso_agora || 0) - parado;
        const pedido = qtdPorEquip[equipId] || 0;
        if(pedido > disponivel){
          texto = `Passa do estoque: restam apenas ${disponivel} ${disponivel === 1 ? "unidade" : "unidades"} de "${equip.nome}" ${disponivel === 1 ? "livre" : "livres"} agora (${equip.em_uso_agora || 0} já em uso${parado ? ", " + parado + " em manutenção" : ""} de ${equip.quantidade_total_efetiva} cadastradas) — você está alocando ${pedido}. Para seguir, confirme abaixo.`;
          excedeuEstoque = true;
        }
      } else if(equip && equip.quantidade_total_efetiva == null){
        // sem quantidade_total cadastrada e sem unidades cadastradas (ver quantidade_total_efetiva,
        // app/utils/estoque.py:equip_json_com_uso): não há como calcular excesso para este item — só avisa,
        // nunca bloqueia
        texto = `Este equipamento não tem quantidade total cadastrada — não é possível avisar se a quantidade excede o estoque real.`;
      }
      aviso.style.display = texto ? "" : "none";
      aviso.textContent = texto;
    }
  });
  excecaoEstoque(excedeuEstoque);
  const acessorios = recalcularAcessorios();
  const desconto = parseFloat(document.getElementById("desconto").value) || 0;
  const acrescimo = parseFloat(document.getElementById("acrescimo").value) || 0;
  const frete = parseFloat(document.getElementById("frete").value) || 0;
  const total = Math.round((subtotal + acessorios - desconto + acrescimo + frete) * 100) / 100;
  document.getElementById("v-subtotal").textContent = moeda(subtotal);
  document.getElementById("v-total").textContent = document.getElementById("barra-total").textContent = moeda(total);
  if(VALOR_ATUAL !== null){
    const dif = Math.round((total - VALOR_ATUAL) * 100) / 100;
    document.getElementById("v-atual").textContent = moeda(VALOR_ATUAL);
    document.getElementById("v-diferenca").textContent = (dif > 0 ? "+ " : dif < 0 ? "− " : "") + moeda(Math.abs(dif));
    document.getElementById("bloco-diferenca").classList.toggle("mudou", Math.abs(dif) >= 0.01);
  }
  ULTIMO = {subtotal, acessorios, desconto, acrescimo, frete, total};
  mostrarAvisoValores();
  return total;
}

// ---- acessórios (preço único): valor = quantidade × preço; a linha que já estava no contrato com o mesmo acessório mantém o preço combinado
function precoDoAcessorio(linha, acessorio){
  const orig = linha._orig;
  if(orig && acessorio && orig.equipamento_id === acessorio.id && orig.valor_unitario != null) return orig.valor_unitario;
  return acessorio ? acessorio.preco : 0;
}
function recalcularAcessorios(){
  let soma = 0;
  document.querySelectorAll("#acessorios .calc-acessorio").forEach(linha => {
    const acessorio = ACESSORIOS.find(a => a.id === parseInt(linha.querySelector(".a-equip").value));
    const qtd = parseInt(linha.querySelector(".a-qtd").value) || 0;
    const preco = precoDoAcessorio(linha, acessorio);
    const valor = Math.round(preco * 100) * Math.max(qtd, 0) / 100;
    linha.querySelector(".a-preco").value = moeda(preco);
    linha.querySelector(".a-valor").value = moeda(valor);
    const nota = linha.querySelector(".a-nota");
    const catalogo = acessorio ? acessorio.preco : 0;
    const mantido = Math.abs(preco - catalogo) >= 0.01;
    nota.style.display = mantido ? "" : "none";
    nota.textContent = mantido ? `Preço combinado no contrato mantido (${moeda(preco)}). O catálogo hoje: ${moeda(catalogo)}.` : "";
    soma += valor;
  });
  soma = Math.round(soma * 100) / 100;
  document.getElementById("v-acessorios").textContent = moeda(soma);
  document.getElementById("linha-acessorios").style.display = document.querySelectorAll("#acessorios .calc-acessorio").length ? "" : "none";
  return soma;
}
function novoAcessorio(preset){
  const node = document.getElementById("acessorio-template").content.cloneNode(true);
  const linha = node.querySelector(".calc-acessorio");
  const select = node.querySelector(".a-equip");
  ACESSORIOS.forEach(a => {
    const opt = document.createElement("option");
    opt.value = a.id;
    opt.textContent = a.nome + " — " + moeda(a.preco) + (a.inativo ? " (inativo)" : "");     // o nome é digitado: entra como texto, nunca como HTML
    select.appendChild(opt);
  });
  if(preset){
    linha._orig = preset;      // como a linha está gravada no contrato (acessório, quantidade e preço combinado)
    node.querySelector(".a-linha").value = preset.id;
    select.value = preset.equipamento_id;
    node.querySelector(".a-qtd").value = preset.quantidade;
  }
  node.querySelectorAll("input,select").forEach(el => el.addEventListener("input", recalcular));
  node.querySelector(".a-remove").addEventListener("click", ev => {
    ev.target.closest(".calc-acessorio").remove();
    recalcular();
  });
  document.getElementById("acessorios").appendChild(node);
  recalcular();
}

function novaLinha(preset){
  const protegida = !!(preset && preset.protegido);
  const tpl = document.getElementById(protegida ? "linha-protegida-template" : "linha-template");
  const node = tpl.content.cloneNode(true);
  const linha = node.querySelector(".calc-line");
  if(preset && preset.id){
    linha._orig = preset;  // como o item está gravado no contrato (preço combinado, quantidade, período)
    node.querySelector(".l-item-id").value = preset.id;
  }
  if(protegida){
    const equip = EQUIPAMENTOS.find(e => e.id === preset.equipamento_id);
    node.querySelector(".l-equip").value = preset.equipamento_id || "";
    node.querySelector(".l-qtd").value = preset.quantidade;
    node.querySelector(".l-periodo").value = preset.periodo || "";
    node.querySelector(".l-nome").value = equip ? equip.nome : (preset.descricao_original || "");
    node.querySelector(".l-contratado").value = preset.contratado;
    if(preset.quantidade === 0){  // trazido por remessa: sem valor no contrato original
      node.querySelector(".l-nota").textContent = "Item entregue por remessa: o valor é cobrado na devolução, pelos dias em que ficar com o cliente. Quantidade e período só mudam por um relatório; o número de controle pode ser corrigido aqui.";
    }
    node.querySelector(".l-periodo-nome").value = NOMES_PERIODO[preset.periodo] || "—";
    if(preset.numero_controle) node.querySelector(".l-controle").value = preset.numero_controle;
    node.querySelectorAll("input").forEach(el => el.addEventListener("input", recalcular));
    montarCampoPatrimonio(node.querySelector(".l-controle"), unidadesDe(preset.equipamento_id), preset.numero_controle || "", recalcular, false);
    document.getElementById("linhas").appendChild(node);
    recalcular();
    return;
  }
  const select = node.querySelector(".l-equip");
  EQUIPAMENTOS.forEach(e => {
    const opt = document.createElement("option");
    opt.value = e.id;
    opt.textContent = e.nome + (e.categoria ? " [" + e.categoria + "]" : "") + (e.cortesia ? " (cortesia)" : "") + (e.bloqueado_manutencao ? "  (em manutenção — indisponível)" : "");
    select.appendChild(opt);
  });
  if(preset){
    if(preset.equipamento_id) select.value = preset.equipamento_id;
    if(preset.quantidade) node.querySelector(".l-qtd").value = preset.quantidade;
    if(preset.periodo) node.querySelector(".l-periodo").value = preset.periodo;
    if(preset.numero_controle) node.querySelector(".l-controle").value = preset.numero_controle;
  }
  node.querySelectorAll("input,select").forEach(el => el.addEventListener("input", recalcular));
  // nº de patrimônio: lista das unidades do equipamento escolhido (só as livres podem ser escolhidas);
  // equipamento sem unidades cadastradas continua com o campo de texto opcional
  function refazerPatrimonio(manter){
    const campo = linha.querySelector(".l-controle");
    const unidades = unidadesDe(select.value);
    const atual = campo.value;
    const valor = (manter || unidades.some(u => u.patrimonio === atual)) ? atual : "";
    // exigir a escolha só em linha nova ou quando o equipamento da linha mudou (contrato antigo segue editável)
    const exigir = unidades.length > 0 && (!linha._orig || String(linha._orig.equipamento_id) !== String(select.value));
    montarCampoPatrimonio(campo, unidades, valor, recalcular, exigir);
    recalcular();
  }
  select.addEventListener("change", () => refazerPatrimonio(false));
  refazerPatrimonio(true);
  node.querySelector(".l-remove").addEventListener("click", (ev) => {
    ev.target.closest(".calc-line").remove();
    recalcular();
  });
  document.getElementById("linhas").appendChild(node);
  recalcular();
}

document.getElementById("add-linha").addEventListener("click", () => novaLinha());
const botaoAcessorio = document.getElementById("add-acessorio");
if(botaoAcessorio) botaoAcessorio.addEventListener("click", () => novoAcessorio());
document.getElementById("desconto").addEventListener("input", recalcular);
document.getElementById("acrescimo").addEventListener("input", recalcular);
document.getElementById("frete").addEventListener("input", recalcular);

// antes de salvar: valores inválidos não passam, desconto alto pede confirmação (o servidor confere de novo)
// e, ao editar, mostra a diferença de valor e pede confirmação
document.getElementById("calc-form").addEventListener("submit", async ev => {
  const form = ev.currentTarget, botao = ev.submitter;
  if(form.dataset.respondido) return;                       // já respondeu às perguntas abaixo: este é o envio de verdade
  const total = recalcular();
  const s = situacaoDosValores();
  const campoConfirma = document.getElementById("confirmar-desconto");
  campoConfirma.value = "";
  if(s && s.grave){ ev.preventDefault(); avisar(s.texto); return; }
  const perguntas = [];                                     // cada uma: o texto, o botão que confirma e (se o servidor confere) o campo que leva a resposta
  if(s && s.alto) perguntas.push({texto: `Desconto de ${s.pct}% do valor dos itens (${moeda(ULTIMO.desconto)} sobre ${moeda(ULTIMO.subtotal)}).

O desconto está certo?`, acao: "Sim, está certo", campo: campoConfirma});
  // início do contrato mais de 1 ano à frente de hoje (quase sempre o ano digitado errado): pergunta antes de enviar; o servidor confere de novo. O início que o contrato já tinha não pergunta.
  const campoInicioDistante = document.getElementById("confirmar-inicio-distante");
  campoInicioDistante.value = "";
  const inicioDigitado = (document.getElementById("data-hora-inicio").value || "").slice(0, 16);
  if(LIMITE_INICIO && inicioDigitado && inicioDigitado.slice(0, 10) > LIMITE_INICIO && inicioDigitado !== INICIO_ATUAL){
    const v = inicioDigitado.slice(0, 10).split("-");
    perguntas.push({texto: "O início do contrato (" + v[2] + "/" + v[1] + "/" + v[0] + " " + inicioDigitado.slice(11) + ") está mais de 1 ano à frente de hoje.\n\nA data está certa?", acao: "Sim, está certa", campo: campoInicioDistante});
  }
  // mudar o início recalcula a cobrança das devoluções já lançadas: avisa antes
  const inicioNovo = (document.getElementById("data-hora-inicio").value || "").slice(0, 16);
  if(DEVOLUCOES_COBRADAS > 0 && INICIO_ATUAL && inicioNovo !== INICIO_ATUAL){
    perguntas.push({texto: `Mudar o início do contrato recalcula a cobrança ${DEVOLUCOES_COBRADAS === 1 ? 'da devolução já lançada' : `das ${DEVOLUCOES_COBRADAS} devoluções já lançadas`} — o valor ${DEVOLUCOES_COBRADAS === 1 ? 'dela' : 'delas'} pode mudar.

Continuar?`, acao: "Continuar"});
  }
  const dif = VALOR_ATUAL === null ? 0 : Math.round((total - VALOR_ATUAL) * 100) / 100;
  if(Math.abs(dif) >= 0.01){
    const sinal = dif > 0 ? "+ " : "− ";
    perguntas.push({texto: `O valor do contrato vai mudar de ${moeda(VALOR_ATUAL)} para ${moeda(total)} (${sinal}${moeda(Math.abs(dif))}).\n\nSalvar mesmo assim?`, acao: "Salvar"});
  }
  if(!perguntas.length) return;
  ev.preventDefault();                                      // o envio espera as respostas; um "Cancelar" em qualquer uma para tudo
  for(const p of perguntas){
    if(!await perguntar(p.texto, {acao: p.acao})) return;
    if(p.campo) p.campo.value = "1";
  }
  reenviar(form, botao);
});

function toLocalDatetimeValue(d){
  const pad = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

if(ITENS_EXISTENTES.length){
  ITENS_EXISTENTES.forEach(it => novaLinha(it));
  if(document.getElementById("acessorios")) ACESSORIOS_EXISTENTES.forEach(a => novoAcessorio(a));
} else {
  const campoInicio = document.getElementById("data-hora-inicio");
  const campoTermino = document.getElementById("data-hora-termino");
  if(!campoInicio.value){
    const agora = new Date();
    const amanha = new Date(agora.getTime() + 24*60*60*1000);
    campoInicio.value = toLocalDatetimeValue(agora);
    campoTermino.value = toLocalDatetimeValue(amanha);
  }
  novaLinha();
}

// ---- busca de cliente ----
const buscaInput = document.getElementById("cliente-busca");
const clienteIdInput = document.getElementById("cliente-id");
const resultadosDiv = document.getElementById("cliente-resultados");
let buscaTimeout;

// o navegador não valida campo oculto (é o cliente_id que é obrigatório): sem isto, quem digita o
// nome e não escolhe na lista envia mesmo assim — e o servidor devolve "Field required" (422),
// perdendo o formulário. Marcando o campo VISÍVEL como inválido enquanto não houver cliente
// escolhido, o navegador barra o envio e a mensagem aparece abaixo do campo (nada recarrega)
function sincronizarCliente(){
  buscaInput.setCustomValidity(clienteIdInput.value ? "" : "Digite o nome e escolha o cliente na lista.");
}
sincronizarCliente();

// a exceção de restrição só vale para o cliente que a trouxe: escolhendo outro, o bloco some (e não é enviado)
const blocoExcecao = document.getElementById("bloco-excecao");
function ajustarExcecao(clienteId){
  if(!blocoExcecao) return;
  const mesmo = String(clienteId) === blocoExcecao.dataset.cliente;
  blocoExcecao.style.display = mesmo ? "" : "none";
  blocoExcecao.querySelectorAll("input").forEach(el => el.disabled = !mesmo);
}

// UI-11: ninguém com esse nome. O cadastro abre em outra aba e o contrato começado fica como está; na volta a esta aba a busca é refeita sozinha
function oferecerCadastro(){
  resultadosDiv.innerHTML = '<div class="cliente-novo" id="cliente-novo"><span>Nenhum cliente encontrado.</span> <a class="btn btn-accent btn-sm" href="/clientes/novo" target="_blank" rel="noopener">Cadastrar cliente novo</a>'
    + '<span class="faint">Abre em outra aba. Este contrato continua aqui como está.</span></div>';
}
function refazerBusca(){
  if(!document.hidden && document.getElementById("cliente-novo")) buscarClientes();
}
document.addEventListener("visibilitychange", refazerBusca);      // voltou de outra aba
window.addEventListener("focus", refazerBusca);                   // voltou de outra janela

buscaInput.addEventListener("input", () => {
  clienteIdInput.value = "";
  sincronizarCliente();
  buscarClientes();
});
function buscarClientes(){
  clearTimeout(buscaTimeout);
  const termo = buscaInput.value.trim();
  if(termo.length < 2){ resultadosDiv.innerHTML = ""; return; }
  buscaTimeout = setTimeout(async () => {
    const resp = await fetch("/clientes/buscar.json?q=" + encodeURIComponent(termo));
    const dados = await resp.json();
    resultadosDiv.innerHTML = "";
    if(!dados.length){ oferecerCadastro(); return; }
    const box = document.createElement("div");
    box.style.cssText = "position:absolute; top:2px; left:0; right:0; background:var(--surface); border:1px solid var(--border); border-radius:var(--r-md); box-shadow:var(--shadow-pop); z-index:10; max-height:220px; overflow-y:auto;";
    dados.forEach(c => {
      const item = document.createElement("div");
      item.style.cssText = "padding:8px 12px; cursor:pointer; font-size:var(--fs-sm); border-bottom:1px solid var(--border);";
      item.textContent = c.nome + (c.cpf_cnpj ? " — " + c.cpf_cnpj : "");
      item.addEventListener("click", () => {
        buscaInput.value = c.nome;
        clienteIdInput.value = c.id;
        resultadosDiv.innerHTML = "";
        ajustarExcecao(c.id);
        sincronizarCliente();
        // "change" (não "input": o "input" acima apagaria o cliente escolhido) — é o que faz a
        // mensagem de erro do campo sumir
        buscaInput.dispatchEvent(new Event("change", {bubbles: true}));
      });
      box.appendChild(item);
    });
    resultadosDiv.appendChild(box);
  }, 250);
}

// se o servidor recusar o envio, base.html devolve o que estava preenchido (ver "Manter o que foi
// digitado"): aqui a página cria as linhas de item que faltarem e refaz as contas
document.getElementById("calc-form").addEventListener("locacao:preparar-restauracao", ev => {
  const linhasNecessarias = ev.detail.contagens["equipamento_id"] || 0;
  while(document.querySelectorAll("#linhas .calc-line").length < linhasNecessarias) novaLinha();
  if(document.getElementById("acessorios")){
    const acessoriosNecessarios = ev.detail.contagens["acessorio_id"] || 0;
    while(document.querySelectorAll("#acessorios .calc-acessorio").length < acessoriosNecessarios) novoAcessorio();
  }
});
document.getElementById("calc-form").addEventListener("locacao:restaurado", () => {
  sincronizarCliente();
  recalcular();
});
