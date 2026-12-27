# Instalação v0.9.4 beta

## Novo servidor — Debian 13 amd64

Requer Debian 13 amd64 com systemd, Python 3.13, acesso à internet e terminal SSH interativo. Recomenda-se 4 GiB de RAM ou mais e CPU de quatro threads; espaço livre de vários GB para fontes, builds e gravações. A instalação não sobrescreve um servidor já configurado.

```bash
sudo apt update
sudo apt install -y git
git clone https://github.com/py2pe/SmartScanner.git
cd SmartScanner
sudo bash install.sh
```

O instalador instala as dependências Debian, cria usuário de serviço e venv, baixa o DSD-neo em revisão fixa e valida os hashes das dependências, compila os três motores localmente, testa as bibliotecas e executa os testes unitários e o benchmark DMR sintético de quatro portadoras. Depois solicita uma senha de administração (12 caracteres ou mais) e instala a regra udev e o serviço systemd. Nenhuma transmissão é gravada durante o teste. O serviço não é iniciado automaticamente. Não altera drivers DVB globalmente nem inicia gravação.

A opção `--jobs 1` limita a compilação em hosts pequenos. O padrão é 2. Por padrão o painel escuta somente em 127.0.0.1:5000; use túnel SSH:

```bash
ssh -L 5000:127.0.0.1:5000 usuario@servidor
```

Abra http://127.0.0.1:5000 e autentique com admin e a senha criada. A opção `--lan` permite bind em todas as interfaces; use apenas rede confiável, VPN ou proxy HTTPS. Nunca exponha HTTP Basic diretamente à Internet.

## Configure os RTLs

```bash
lsusb
/opt/sdr-smartscanner/decoder/bin/dsd-neo --rtl-list
sudo nano /opt/sdr-smartscanner/data/config.json
```

O config traz quatro seriais **fictícios** e faixas de exemplo, não frequências autorizadas. Remova entradas para receptores ausentes e ajuste id, serial, faixa, ganho e PPM. Configure apenas sinais cuja recepção e gravação são permitidas. Todos os caminhos de gravação automática estão desabilitados inicialmente. Consulte `configure_automatic.py --help`, `configure_automatic_fm.py --help`, `authorize_digital.py --help` e `configure_fm.py --help` na pasta /opt/sdr-smartscanner/app para configurar escopos explícitos.

```bash
sudo /opt/sdr-smartscanner/venv/bin/python /opt/sdr-smartscanner/app/scanner.py --check
sudo systemctl enable --now sdr-smartscanner
sudo systemctl status sdr-smartscanner --no-pager
```

Se a recepção mostrar driver ocupado, pare outros programas que utilizem os mesmos RTLs; não remova globalmente drivers que outros serviços precisam.

## Atualizar instalação existente v0.9.3

Use `sudo bash app/upgrade.sh` — não execute install.sh. O script preserva configurações, banco, gravações e motor anterior, testa quatro canais DMR offline e faz backup da aplicação. Consulte [procedimento e retorno](UPGRADE-094.md). Em uma instalação nova, não existe motor legado.

## Demonstração sem RF

Abra [demo.html](telas/demo.html) localmente, ou execute modo simulado (não utiliza USB):
```bash
sudo apt install python3 python3-venv python3-numpy python3-scipy
python3 -m venv --system-site-packages .venv
.venv/bin/python app/scanner.py --simulate --data "$(mktemp -d)" --port 5000
```

## Testes

```bash
cd app
../.venv/bin/python -m unittest discover -s tests -v
cd ..
.venv/bin/python -m unittest test_recovery -v
```

O benchmark usa uma fixture DMR sintética da revisão upstream baixada no servidor. Não testa USB, outros protocolos, ou dois slots ativos; não é medida de cobertura RF. A instalação limpa ainda não foi executada ponta a ponta em uma máquina nova. Em caso de falha, preserve o diretório parcial e não sobrescreva dados existentes.
