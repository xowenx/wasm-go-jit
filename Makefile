# Each lab has an isolated build. Keep the measured workloads serial.
.NOTPARALLEL:
.PHONY: check test reproduce compiler compare ssa shadow-stack syscall loader-check loader loader-next-check loader-next
export GOTOOLCHAIN = local
export GOWORK = off

check:
	python3 tools/check.py

test: check
	cd experiments/compare && go vet ./... && go test ./...
	cd experiments/compiler && go vet ./... && go test ./...
	cd experiments/ssa && go vet ./... && go test ./...
	cd experiments/shadow-stack && CGO_ENABLED=0 go test -count=1 ./...

# Opt in to the separate loader study. Only a live replay needs the network.
loader-check:
	python3 -u experiments/loader/check.py

loader:
	bash experiments/loader/run.sh

loader-next-check:
	python3 -u experiments/loader/next/check.py

loader-next:
	bash experiments/loader/next/run.sh

compiler:
	sh experiments/compiler/run.sh

compare:
	sh experiments/compare/run.sh

ssa:
	sh experiments/ssa/run.sh

shadow-stack:
	sh experiments/shadow-stack/verify.sh

syscall:
	sh experiments/syscall/run.sh

reproduce: test compiler compare ssa shadow-stack syscall
