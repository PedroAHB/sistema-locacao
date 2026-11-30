// A conta do valor de um item na tela (preço x quantidade x período) e o formato em reais. Existe aqui UMA vez só: a Calculadora (contrato) e o novo relatório
// (equipamento novo da remessa) usam este arquivo. É a MESMA conta de `calcular_valor_item` (app/utils/cobranca.py): tests/test_paridade_do_calculo_js_python.py
// compara as duas, centavo por centavo. Mude aqui e lá juntas.
function unidadesDe(equipId){ return UNIDADES[String(equipId)] || []; }   // UNIDADES vem do bloco "dados-da-pagina" de cada tela

function moeda(v){
  return "R$ " + (v || 0).toLocaleString("pt-BR", {minimumFractionDigits:2, maximumFractionDigits:2});
}

function calcularValor(equip, qtd, periodo){
  if(!equip) return 0;
  const preco = equip["preco_" + periodo];
  if(preco === null || preco === undefined) return 0;
  if(equip.tipo_precificacao === "por_peca_dia"){
    const dias = {diaria:1, semana:7, quinzena:15, mes:30}[periodo];
    return Math.round(preco * qtd * dias * 100) / 100;
  }
  return Math.round(preco * qtd * 100) / 100;
}
