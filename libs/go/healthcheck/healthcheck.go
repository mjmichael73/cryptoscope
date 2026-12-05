// Package healthcheck gives the distroless Go services a container
// HEALTHCHECK mode.
//
// The service images ship on distroless/static: no shell, no curl, no wget,
// so orchestrator probes cannot shell out to anything. Every Go binary
// therefore answers `-healthcheck` by issuing one loopback HTTP GET against
// its own health/metrics endpoint and exiting 0 or 1, which is exactly what
// Docker's HEALTHCHECK and Swarm's compose healthcheck need.
package healthcheck

import (
	"net/http"
	"os"
	"time"
)

// Flag is the argument that switches a binary into healthcheck mode.
const Flag = "-healthcheck"

// MaybeRun exits the process with the probe result when args select
// healthcheck mode, and reports whether it did. url is the loopback address
// to probe, for example "http://127.0.0.1:9100/metrics".
func MaybeRun(args []string, url string) bool {
	for _, arg := range args[1:] {
		if arg == Flag {
			os.Exit(Run(url))
		}
	}
	return false
}

// Run probes url once and returns a process exit code: 0 when the endpoint
// answered with a success status, 1 otherwise.
func Run(url string) int {
	client := &http.Client{Timeout: 3 * time.Second}
	resp, err := client.Get(url)
	if err != nil {
		return 1
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 200 && resp.StatusCode < 400 {
		return 0
	}
	return 1
}
