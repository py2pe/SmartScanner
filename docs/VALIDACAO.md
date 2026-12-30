# Validação e limites — v1.0.0

A versão pública é baseada no código RC3 aprovado pelo autor em 29/12/2026. Motor SDR, canalização, classificação, AFC/AGC, áudio e política de gravação são os mesmos. A numeração, documentação e script de atualização foram preparados para a distribuição pública.

| Evidência | Resultado |
|---|---|
| Aplicação, Python 3.12 e 3.13 | 118/118 testes por versão |
| Recuperação de backup | 3/3 testes |
| Formulário único em JavaScript (DOM simulado) | Aprovado |
| Atualizações v0.9.4 → RC1 → RC2 → RC3 em VM | Aprovadas pelo operador |
| Instalação limpa RC3 em Debian 13.8 amd64, VirtualBox, 1 vCPU, ~2 GiB RAM | Aprovada |
| RTL-SDR Blog V4, R828D, xHCI, 2,4 MS/s | Detectado e usado em RF |
| Endereço privado LAN, interface e cadastro USB | Aprovados |
| Múltiplas faixas sequenciais, inclusão/remoção USB e autorização por faixa | Aprovados |
| Modo clássico e multicanal em RF; FM, DMR e TETRA | Operador confirmou áudio excelente; FM/DMR simultâneos observados |
| Quatro decodificadores DMR simultâneos offline com IQ sintético e motores reais | 4/4 WAV válidos; 9,36 s por canal no ensaio de 15 s; nenhum bloco acima de 150 ms na RC3 |
| Quatro canais ocupados em RF | Observados; candidatos em validação não equivalem a quatro gravações simultâneas |

A instalação limpa executa o benchmark offline, sem USB ou gravações reais. O teste DMR não certifica todos os protocolos, ambos os slots ativos ou a recepção de quatro conversas reais em paralelo. Outros protocolos disponíveis no motor (P25 Phase 1/2 e NXDN) dependem da recepção e do ambiente; P25 Phase 2 ainda não passou por homologação RF completa. Operação longa, vários RTL físicos em paralelo e capacidade máxima de 16 decodificadores ainda exigem medição no ambiente de destino.

## Comportamento esperado

Cada RTL varre faixas não contíguas sequencialmente. Até quatro portadoras podem ser processadas na mesma janela útil de RF; o teto global de projeto é 16. Uma chamada ativa pode retardar o retorno às outras janelas. O modo multicanal mantém indicação beta. Não há promessa de captar todas as transmissões. A recepção próxima a transmissor pode saturar o tuner mesmo com clipping digital zero. Em VM, use xHCI e confirme estabilidade USB. A gravação depende de voz clara validada e autorização do operador; não há quebra de criptografia.
