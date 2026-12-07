// SPDX-FileCopyrightText: Copyright The OVN-Kubernetes Contributors
// SPDX-License-Identifier: Apache-2.0

package requires

import (
	"testing"

	"github.com/ovn-kubernetes/ovn-kubernetes/test/e2e/deploymentconfig"
	"github.com/ovn-kubernetes/ovn-kubernetes/test/e2e/deploymentconfig/api"
)

// platform is a deployment config that only knows which settings are enabled.
type platform struct {
	api.DeploymentConfig
	enabled map[api.Config]bool
}

func (p platform) IsConfigurationEnabled(config api.Config) bool { return p.enabled[config] }

func TestLabelFilter(t *testing.T) {
	for _, tc := range []struct {
		name, gateway string
		ipv4, ipv6    bool
		filter, want  string
	}{
		{"shared IPv4", "shared", true, false, "", "!(Requires:LocalGateway) && !(Requires:IPv6)"},
		{"shared dual-stack", "shared", true, true, "", "!(Requires:LocalGateway) && !(Requires:NoIPv6)"},
		{"local IPv4", "local", true, false, "", "!(Requires:IPv6)"},
		{"local IPv6", "local", false, true, "", "!(Requires:NoIPv6) && !(Requires:NoIPv6InLocalGateway)"},
		{"families not declared", "local", false, false, "", ""},
		{"with a filter", "local", true, false, "a || b", "(a || b) && !(Requires:IPv6)"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("OVN_GATEWAY_MODE", tc.gateway)
			deploymentconfig.Set(platform{enabled: map[api.Config]bool{api.PlatformIPv4: tc.ipv4, api.PlatformIPv6: tc.ipv6}})
			if got := LabelFilter(tc.filter); got != tc.want {
				t.Errorf("got filter %q, want %q", got, tc.want)
			}
		})
	}
}
