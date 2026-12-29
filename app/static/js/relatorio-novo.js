// Relatório novo ou corrigido: itens, tipo, valores, simulação da cobrança e equipamentos novos da remessa.
// (Antes ficava dentro de app/templates/locacoes_relatorio_novo.html; foi para um arquivo próprio na Fase 6.)
// os dados que o servidor monta para esta tela ficam no bloco "dados-da-pagina", no HTML
const DADOS_DA_PAGINA = JSON.parse(document.getElementById("dados-da-pagina").textContent);
const EQUIPAMENTOS_CATALOGO = DADOS_DA_PAGINA.equipamentos;
const ACESSORIOS_CATALOGO = DADOS_DA_PAGINA.acessorios;       // acessórios (preço único) que a remessa pode entregar: {id, nome, preco, inativo}
const ACESSORIOS_DA_REMESSA = DADOS_DA_PAGINA.acessoriosDaRemessa;       // os que esta remessa já entregou (só ao corrigir)
const TEM_ACESSORIOS = DADOS_DA_PAGINA.temAcessorios;      // o contrato tem acessórios (preço único): as tabelas de valor ganham a coluna "Acessórios"
const UNIDADES = DADOS_DA_PAGINA.unidades;  // equipamento -> unidades (patrimônios), com quem está livre
// (unidadesDe, moeda e calcularValor estão em calculo.js, que a Calculadora e o novo relatório usam)

// troca: o "Nº de patrimônio novo" é a lista das unidades do equipamento que entra (o substituto escolhido, ou o
// do próprio item); equipamento sem unidades cadastradas continua com o campo de texto
document.querySelectorAll('#tabela-itens tbody tr[data-equip]').forEach(function(tr){
  const selSub = tr.querySelector('select[name="equipamento_substituto_id"]');
  if(!selSub) return;
  function refazerPatrimonioNovo(manter){
    const campo = tr.querySelector('[name="patrimonio_novo"]');
    const unidades = unidadesDe(selSub.value || tr.dataset.equip);
    const atual = campo.value;
    const valor = (manter || unidades.some(function(u){ return u.patrimonio === atual; })) ? atual : '';
    const campoNovo = montarCampoPatrimonio(campo, unidades, valor, null, false);
    if(unidades.length) campoNovo.style.width = '190px';
  }
  selSub.addEventListener('change', function(){ refazerPatrimonioNovo(false); });
  refazerPatrimonioNovo(true);
});

// equipamento parado por manutenção aparece sinalizado também na lista de substitutos da troca
document.querySelectorAll('select[name="equipamento_substituto_id"] option').forEach(function(o){
  const eq = EQUIPAMENTOS_CATALOGO.find(function(e){ return String(e.id) === o.value; });
  if(eq && eq.bloqueado_manutencao) o.textContent += '  (em manutenção — indisponível)';
});

function recalcularLinhasNovas(){
  let excedeuEstoque = false;
  const qtdPorEquip = {};
  document.querySelectorAll('#linhas-novos .calc-line').forEach(function(linha){
    const equipId = parseInt(linha.querySelector('.ln-equip').value);
    const qtd = parseInt(linha.querySelector('.ln-qtd').value) || 0;
    qtdPorEquip[equipId] = (qtdPorEquip[equipId] || 0) + qtd;
  });
  document.querySelectorAll('#linhas-novos .calc-line').forEach(function(linha){
    const equipId = parseInt(linha.querySelector('.ln-equip').value);
    const equip = EQUIPAMENTOS_CATALOGO.find(e => e.id === equipId);
    const qtd = parseInt(linha.querySelector('.ln-qtd').value) || 0;
    const periodo = linha.querySelector('.ln-periodo').value;
    linha.querySelector('.ln-valor').value = moeda(calcularValor(equip, qtd, periodo));

    const aviso = linha.querySelector('.ln-aviso');
    if(aviso){
      let texto = '';
      if(equip && equip.bloqueado_manutencao){
        texto = `"${equip.nome}" está em manutenção e não está disponível para novos contratos.`;
      } else if(equip && equip.quantidade_total_efetiva != null){
        const parado = equip.em_manutencao || 0;
        const disponivel = equip.quantidade_total_efetiva - (equip.em_uso_agora || 0) - parado;
        const pedido = qtdPorEquip[equipId] || 0;
        if(pedido > disponivel){
          texto = `Passa do estoque: restam apenas ${disponivel} ${disponivel === 1 ? 'unidade' : 'unidades'} de "${equip.nome}" ${disponivel === 1 ? 'livre' : 'livres'} agora (${equip.em_uso_agora || 0} já em uso${parado ? ', ' + parado + ' em manutenção' : ''} de ${equip.quantidade_total_efetiva} cadastradas) — você está alocando ${pedido}. Para seguir, confirme abaixo.`;
          excedeuEstoque = true;
        }
      } else if(equip && equip.quantidade_total_efetiva == null){
        // sem quantidade_total cadastrada e sem unidades cadastradas (ver quantidade_total_efetiva,
        // app/utils/estoque.py:equip_json_com_uso): não há como calcular excesso para este item — só avisa,
        // nunca bloqueia
        texto = `Este equipamento não tem quantidade total cadastrada — não é possível avisar se a quantidade excede o estoque real.`;
      }
      aviso.style.display = texto ? '' : 'none';
      aviso.textContent = texto;
    }
  });
  excecaoEstoque(excedeuEstoque);
}
function novaLinhaEquipamentoNovo(){
  const tpl = document.getElementById('linha-novo-template');
  const node = tpl.content.cloneNode(true);
  const select = node.querySelector('.ln-equip');
  EQUIPAMENTOS_CATALOGO.forEach(function(e){
    const opt = document.createElement('option');
    opt.value = e.id;
    opt.textContent = e.nome + (e.categoria ? ' [' + e.categoria + ']' : '') + (e.cortesia ? ' (cortesia)' : '') + (e.bloqueado_manutencao ? '  (em manutenção — indisponível)' : '');
    select.appendChild(opt);
  });
  node.querySelectorAll('input,select').forEach(el => el.addEventListener('input', recalcularLinhasNovas));
  const linhaNova = node.querySelector('.calc-line');
  function refazerPatrimonioNovaLinha(){
    const campo = linhaNova.querySelector('.ln-controle');
    const unidades = unidadesDe(select.value);
    const valor = unidades.some(function(u){ return u.patrimonio === campo.value; }) ? campo.value : '';
    montarCampoPatrimonio(campo, unidades, valor, recalcularLinhasNovas, true);
    recalcularLinhasNovas();
  }
  select.addEventListener('change', refazerPatrimonioNovaLinha);
  refazerPatrimonioNovaLinha();
  node.querySelector('.ln-remove').addEventListener('click', function(ev){
    ev.target.closest('.calc-line').remove();
  });
  document.getElementById('linhas-novos').appendChild(node);
  recalcularLinhasNovas();
}
document.getElementById('add-linha-novo').addEventListener('click', novaLinhaEquipamentoNovo);

// ---- acessórios entregues na remessa (preço único: valor = quantidade × preço; a linha que já era desta remessa mantém o preço combinado)
function recalcularAcessoriosDaRemessa(){
  document.querySelectorAll('#linhas-acessorios .calc-acessorio').forEach(function(linha){
    const acessorio = ACESSORIOS_CATALOGO.find(function(a){ return a.id === parseInt(linha.querySelector('.a-equip').value); });
    const original = linha._orig;
    const preco = (original && acessorio && original.equipamento_id === acessorio.id && original.valor_unitario != null) ? original.valor_unitario : (acessorio ? acessorio.preco : 0);
    const qtd = Math.max(parseInt(linha.querySelector('.a-qtd').value) || 0, 0);
    linha.querySelector('.a-preco').value = moeda(preco);
    linha.querySelector('.a-valor').value = moeda(Math.round(preco * 100) * qtd / 100);
    const nota = linha.querySelector('.a-nota');
    const catalogo = acessorio ? acessorio.preco : 0;
    const mantido = Math.abs(preco - catalogo) >= 0.01;
    nota.style.display = mantido ? '' : 'none';
    nota.textContent = mantido ? 'Preço combinado mantido (' + moeda(preco) + '). O catálogo hoje: ' + moeda(catalogo) + '.' : '';
  });
}
function novoAcessorioDaRemessa(preset){
  const node = document.getElementById('acessorio-remessa-template').content.cloneNode(true);
  const select = node.querySelector('.a-equip');
  ACESSORIOS_CATALOGO.forEach(function(a){
    const opt = document.createElement('option');
    opt.value = a.id;
    opt.textContent = a.nome + ' — ' + moeda(a.preco) + (a.inativo ? ' (inativo)' : '');        // o nome é digitado: entra como texto, nunca como HTML
    select.appendChild(opt);
  });
  const linha = node.querySelector('.calc-acessorio');
  if(preset){
    linha._orig = preset;
    node.querySelector('.a-linha').value = preset.id;
    select.value = preset.equipamento_id;
    node.querySelector('.a-qtd').value = preset.quantidade;
  }
  node.querySelectorAll('input,select').forEach(function(el){ el.addEventListener('input', recalcularAcessoriosDaRemessa); });
  node.querySelector('.a-remove').addEventListener('click', function(ev){ ev.target.closest('.calc-acessorio').remove(); });
  document.getElementById('linhas-acessorios').appendChild(node);
  recalcularAcessoriosDaRemessa();
}
const botaoAcessorioDaRemessa = document.getElementById('add-acessorio-remessa');
if(botaoAcessorioDaRemessa){
  botaoAcessorioDaRemessa.addEventListener('click', function(){ novoAcessorioDaRemessa(); });
  ACESSORIOS_DA_REMESSA.forEach(function(a){ novoAcessorioDaRemessa(a); });
}

const selTipo = document.getElementById('sel-tipo');
const tabelaItens = document.getElementById('tabela-itens');
const campoTermino = document.getElementById('campo-termino-previsto');
const campoResponsavel = document.getElementById('campo-responsavel');
const blocoRemessaNovos = document.getElementById('bloco-remessa-novos');
const blocoMotivo = document.getElementById('bloco-motivo');
const blocoAssistencia = document.getElementById('bloco-assistencia');
const campoComDefeito = document.getElementById('campo-com-defeito');
const labelMotivo = document.getElementById('label-motivo');
const hintValorPago = document.getElementById('hint-valor-pago');

const HINTS_VALOR_PAGO = {
  remessa: 'A remessa não gera cobrança na entrega. Se o cliente já pagou algo adiantado, informe aqui.',
  troca_parcial: 'A troca não altera o valor do contrato automaticamente. Eventual custo extra (dano, peça) entra aqui.',
  troca_total: 'A troca não altera o valor do contrato automaticamente. Eventual custo extra (dano, peça) entra aqui.',
  assistencia_tecnica: 'A assistência técnica não gera cobrança automática. Eventual custo entra aqui.',
  padrao: 'Pode ser só uma parte do valor calculado, ou nada agora — nem toda devolução é paga na hora.',
};

function autoPreencherDevolucaoTotal(){
  tabelaItens.querySelectorAll('tbody input[name="quantidade"]').forEach(function(input){
    input.value = input.dataset.emPosse || 0;
  });
}

function atualizarBlocos(){
  const tipo = selTipo.value;
  const eh_remessa = tipo === 'remessa';
  const eh_troca = tipo === 'troca_parcial' || tipo === 'troca_total';
  const eh_assistencia = tipo === 'assistencia_tecnica';

  tabelaItens.classList.toggle('tipo-remessa', eh_remessa);
  tabelaItens.classList.toggle('tipo-troca', eh_troca);
  // a escolha do patrimônio das linhas novas só vale (e só é exigida) na remessa
  document.querySelectorAll('#linhas-novos .ln-controle').forEach(function(el){ el.disabled = !eh_remessa; });
  campoTermino.style.display = eh_remessa ? 'flex' : 'none';
  campoResponsavel.classList.toggle('span-2', eh_remessa);
  blocoRemessaNovos.style.display = eh_remessa ? 'block' : 'none';
  // cliente com restrição: só a remessa (que leva mais equipamento) pede a autorização
  document.querySelectorAll('#bloco-excecao').forEach(function(el){ el.hidden = !eh_remessa; });
  document.querySelectorAll('#bloco-excecao input').forEach(function(el){ el.disabled = !eh_remessa; });
  blocoMotivo.style.display = (eh_troca || eh_assistencia) ? 'grid' : 'none';
  // a remessa só entrega equipamento: nada volta com defeito (o servidor também ignora a caixa nesse tipo)
  campoComDefeito.style.display = eh_remessa ? 'none' : '';
  blocoAssistencia.style.display = eh_assistencia ? 'grid' : 'none';
  labelMotivo.textContent = eh_assistencia ? 'Problema identificado' : 'Motivo da troca';
  // a frase de ajuda embaixo do campo Tipo: as seis vêm prontas do servidor, aqui só fica à vista a do tipo escolhido
  document.querySelectorAll('[data-ajuda-tipo]').forEach(function(el){ el.hidden = el.dataset.ajudaTipo !== tipo; });
  hintValorPago.textContent = HINTS_VALOR_PAGO[tipo] || HINTS_VALOR_PAGO.padrao;
}
// o preenchimento automático da Devolução total só roda quando o usuário TROCA para
// esse tipo — não ao carregar a página, para não sobrescrever os valores já
// registrados quando se está editando um relatório desse tipo
selTipo.addEventListener('change', function(){
  atualizarBlocos();
  if (selTipo.value === 'devolucao_total') autoPreencherDevolucaoTotal();
});
atualizarBlocos();
// veio de "Fechar contrato" com a devolução total já escolhida: preenche o que ainda está com o cliente
if(DADOS_DA_PAGINA.autoPreencherDevolucaoTotal) autoPreencherDevolucaoTotal();

const campoData = document.getElementById('input-data-hora');
if(!campoData.value){
  const agora = new Date();
  const pad = n => String(n).padStart(2, '0');
  campoData.value = `${agora.getFullYear()}-${pad(agora.getMonth()+1)}-${pad(agora.getDate())}T${pad(agora.getHours())}:${pad(agora.getMinutes())}`;
}

// Valor calculado da movimentação, ao vivo (o mesmo cálculo que o sistema faz ao salvar) — vira
// linhas na tabela "Valor calculado", ao lado de "Valor contratado" — só informativo, nunca
// preenche "Valor pago" sozinho, porque nem toda devolução é paga na hora. Só existe para
// Devolução total/Parcial: remessa, troca e assistência não geram cobrança automática (ver rota
// /relatorio/simular).
const corpoValorCalculado = document.getElementById('corpo-valor-calculado');
const linhaSemCalculo = document.getElementById('linha-sem-calculo');
const inputValorPago = document.getElementById('input-valor-pago');
const textoSemCalculo = document.getElementById('texto-sem-calculo');
// card azul: sem cálculo (remessa, troca...) mostra o contrato; com cálculo, o valor pendente passa a ser
// pelo valor calculado (vem pronto do servidor, junto com a simulação)
const resumoPago = document.getElementById('resumo-pago');
const RESUMO_PAGO_CONTRATO = resumoPago.innerHTML;
function resumoPagoCalculado(pago, emAberto){
  resumoPago.innerHTML = '<strong>' + moeda(pago) + '</strong> já pago · <strong>' + moeda(emAberto) +
    '</strong> pendentes, pelo valor calculado';
}
const TEXTO_SEM_CALCULO = {
  devolucao_total: 'Preencha a quantidade neste relatório para ver o valor calculado.',
  devolucao_parcial: 'Preencha a quantidade neste relatório para ver o valor calculado.',
  remessa: 'A remessa só registra a entrega e não cobra nada agora — a cobrança nasce na devolução.',
  padrao: 'Este tipo de relatório não gera cobrança automática.',
};
const NOMES_PERIODO_TABELA = {diaria:'Diária', semana:'Semana', quinzena:'Quinzena', mes:'Mês'};
let valorPagoAlterado = DADOS_DA_PAGINA.valorPagoAlterado;
inputValorPago.addEventListener('input', function(){ valorPagoAlterado = true; });

function limparLinhasValorCalculado(){
  document.querySelectorAll('.linha-valor-calculado, .linha-total-calculado').forEach(function(tr){ tr.remove(); });
}

let simularTimer = null;
function agendarSimulacao(){
  clearTimeout(simularTimer);
  simularTimer = setTimeout(simularValorMovimentacao, 300);
}
// volta ao estado vazio e, se o usuário não tiver digitado nada à mão, limpa o campo — evita
// deixar um valor calculado para outro tipo (ex.: sair de Devolução total e ir para Remessa)
function semValorCalculado(){
  limparLinhasValorCalculado();
  textoSemCalculo.textContent = TEXTO_SEM_CALCULO[selTipo.value] || TEXTO_SEM_CALCULO.padrao;
  resumoPago.innerHTML = RESUMO_PAGO_CONTRATO;
  linhaSemCalculo.hidden = false;
  if(!valorPagoAlterado) inputValorPago.value = '';
}
function simularValorMovimentacao(){
  const dataHora = campoData.value;
  if(!dataHora){ semValorCalculado(); return; }
  const params = new URLSearchParams({tipo: selTipo.value, data_hora: dataHora});
  if(DADOS_DA_PAGINA.relatorioId !== null) params.set('relatorio_id_excluir', String(DADOS_DA_PAGINA.relatorioId));
  let algumaQuantidade = false;
  tabelaItens.querySelectorAll('tbody tr[data-equip]').forEach(function(tr){
    const qtd = parseInt(tr.querySelector('[name="quantidade"]').value) || 0;
    const per = tr.querySelector('[name="periodo"]');
    if(qtd > 0) algumaQuantidade = true;
    params.append('locacao_item_id', tr.querySelector('[name="locacao_item_id"]').value);
    params.append('quantidade', qtd);
    params.append('periodo', per ? per.value : '');
  });
  if(!algumaQuantidade){ semValorCalculado(); return; }
  fetch('/locacoes/' + DADOS_DA_PAGINA.locacaoId + '/relatorio/simular?' + params.toString())
    .then(function(r){ return r.json(); })
    .then(function(data){
      if(data.valor === null || !data.itens.length){ semValorCalculado(); return; }
      limparLinhasValorCalculado();
      linhaSemCalculo.hidden = true;
      // cada item já vem do servidor com o valor do equipamento (sem os extras), os extras do contrato
      // no item que os carrega (Devolução total) e o total — a conta é feita lá, uma só vez
      // cada célula leva o rótulo da coluna e, se está em branco, a marca celula-vazia: no celular a linha vira um bloco (DEF-03 da análise do frontend de 16/11/2026)
      const celulaExtra = function(v, rotulo){ return '<td class="num mono' + (v ? '' : ' celula-vazia') + '" data-rotulo="' + rotulo + '">' + (v ? moeda(v) : '—') + '</td>'; };
      const linhas = data.itens.map(function(it){
        const tr = document.createElement('tr');
        tr.className = 'linha-valor-calculado';
        tr.innerHTML =
          '<td class="faint"></td>' +
          '<td class="num mono" data-rotulo="Valor">' + moeda(it.valor) + '</td>' +
          '<td data-rotulo="Período"' + (NOMES_PERIODO_TABELA[it.periodo] ? '' : ' class="celula-vazia"') + '>' + (NOMES_PERIODO_TABELA[it.periodo] || '—') + '</td>' +
          celulaExtra(it.desconto, 'Desconto (R$)') + celulaExtra(it.acrescimo, 'Acréscimo (R$)') + celulaExtra(it.frete, 'Frete (R$)') + (TEM_ACESSORIOS ? celulaExtra(it.acessorios, 'Acessórios (R$)') : '') +
          '<td class="num mono valor-destaque" data-rotulo="Total">' + moeda(it.total) + '</td>';
        tr.firstElementChild.textContent = it.nome;      // o nome do equipamento entra como texto, nunca como HTML
        return tr;
      });
      const linhaTotal = document.createElement('tr');
      linhaTotal.className = 'linha-total-calculado';
      linhaTotal.style.fontWeight = '700';
      linhaTotal.innerHTML =
        '<td>Total calculado</td><td class="num celula-vazia" data-rotulo="Valor">—</td><td class="celula-vazia" data-rotulo="Período">—</td><td class="num celula-vazia" data-rotulo="Desconto (R$)">—</td>' +
        '<td class="num celula-vazia" data-rotulo="Acréscimo (R$)">—</td><td class="num celula-vazia" data-rotulo="Frete (R$)">—</td>' + (TEM_ACESSORIOS ? '<td class="num celula-vazia" data-rotulo="Acessórios (R$)">—</td>' : '') + '<td class="num mono" data-rotulo="Total">' + moeda(data.valor) + '</td>';
      corpoValorCalculado.append(...linhas, linhaTotal);
      resumoPagoCalculado(data.pago, data.em_aberto);
      // não preenche "Valor pago" sozinho: nem toda devolução é paga na hora — quem lança
      // digita o valor manualmente só quando o cliente realmente pagou nesta movimentação
    })
    .catch(function(){ semValorCalculado(); });
}
tabelaItens.addEventListener('input', function(ev){ if(ev.target.matches('[name="quantidade"]')) agendarSimulacao(); });
tabelaItens.addEventListener('change', function(ev){ if(ev.target.matches('[name="periodo"]')) agendarSimulacao(); });
campoData.addEventListener('input', agendarSimulacao);
selTipo.addEventListener('change', agendarSimulacao);
agendarSimulacao();

// se o servidor recusar o envio, base.html devolve o que estava preenchido (ver "Manter o que foi
// digitado"): aqui a página cria as linhas de equipamento novo que faltarem e refaz o que depende delas
const formRelatorio = document.getElementById('form-relatorio');
formRelatorio.addEventListener('locacao:preparar-restauracao', function(ev){
  const linhasNecessarias = ev.detail.contagens['novo_equipamento_id'] || 0;
  while(document.querySelectorAll('#linhas-novos .calc-line').length < linhasNecessarias) novaLinhaEquipamentoNovo();
  if(botaoAcessorioDaRemessa){
    const acessoriosNecessarios = ev.detail.contagens['acessorio_id'] || 0;
    while(document.querySelectorAll('#linhas-acessorios .calc-acessorio').length < acessoriosNecessarios) novoAcessorioDaRemessa();
  }
});
// data muito à frente de hoje (quase sempre o ano digitado errado, 2028 em vez de 2026): pergunta antes de enviar; o servidor confere de novo e só grava com a confirmação.
// Ao corrigir um relatório, a data que ele já tinha não pergunta de novo. O dia-limite vem do servidor (a tela e o servidor concordam, mesmo com o relógio do navegador diferente).
formRelatorio.addEventListener('submit', function(ev){
  if(formRelatorio.dataset.respondido) return;               // a pessoa já disse que a data está certa: este é o envio de verdade
  const confirmacao = document.getElementById('confirmar-data-distante');
  confirmacao.value = '';
  const digitada = campoData.value;
  if(!DADOS_DA_PAGINA.limiteSemConfirmar || !digitada || digitada.slice(0, 10) <= DADOS_DA_PAGINA.limiteSemConfirmar || digitada.slice(0, 16) === DADOS_DA_PAGINA.dataSalva) return;
  const v = digitada.slice(0, 10).split('-');
  const botao = ev.submitter;
  ev.preventDefault();
  perguntar('A data (' + v[2] + '/' + v[1] + '/' + v[0] + ' ' + digitada.slice(11, 16) + ') está mais de ' + DADOS_DA_PAGINA.diasAFrente + ' dias à frente de hoje.\n\nA data está certa?', {acao: 'Sim, está certa'}).then(function(certa){
    if(!certa) return;
    confirmacao.value = '1';
    reenviar(formRelatorio, botao);
  });
});
formRelatorio.addEventListener('locacao:restaurado', function(){
  atualizarBlocos();
  recalcularLinhasNovas();
  recalcularAcessoriosDaRemessa();
  agendarSimulacao();
});

// UI-10: o resumo da barra de salvar (o tipo e quantas peças este relatório leva). As linhas novas e os acessórios só contam na remessa, o único tipo em que o servidor os lê
function atualizarResumoDaBarra(){
  const soma = function(campos){ return Array.from(document.querySelectorAll(campos)).reduce(function(total, c){ return total + Math.max(parseInt(c.value) || 0, 0); }, 0); };
  const remessa = selTipo.value === 'remessa';
  const pecas = soma('#tabela-itens tbody input[name="quantidade"]') + (remessa ? soma('#linhas-novos .ln-qtd') : 0);
  const acessorios = remessa ? soma('#linhas-acessorios .a-qtd') : 0;
  const tipo = document.createElement('strong');
  tipo.textContent = selTipo.selectedOptions[0].textContent;
  document.getElementById('resumo-da-barra').replaceChildren(tipo, ' · ' + pecas + (pecas === 1 ? ' peça' : ' peças') + (acessorios ? ' · ' + acessorios + (acessorios === 1 ? ' acessório' : ' acessórios') : ''));
}
// click: acrescentar e tirar linha
['input', 'change', 'click', 'locacao:restaurado'].forEach(function(evento){ formRelatorio.addEventListener(evento, atualizarResumoDaBarra); });
atualizarResumoDaBarra();
