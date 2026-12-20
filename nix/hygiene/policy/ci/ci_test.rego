package main

valid_nix_config := "allow-import-from-derivation = false\nconnect-timeout = 5\ndownload-buffer-size = 268435456\nfallback = true\n"

valid_step(uses) := {"uses": uses}

path_check_step := {"run": "python3 scripts/ci-paths.py --label test --skip-reason skip -- ."}

nix_install_step(cond) := {
	"if": cond,
	"uses": "DeterminateSystems/nix-installer-action@3138316df39ed29be04236d7ffc686fa525866aa",
}

eval_cache_step := {
	"uses": "actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9",
	"with": {
		"path": "~/.cache/nix/eval-cache-v*",
		"key": "nix-eval-v2-${{ github.workflow }}-${{ runner.os }}-${{ hashFiles('flake.lock') }}",
	},
}

cachix_step(continue_on_error) := {
	"uses": "cachix/cachix-action@982fc1dcbd6f7b2fc2fffb14df5755bd482f4a1d",
	"continue-on-error": continue_on_error,
}

base_workflows := [{
	"path": ".github/workflows/ci.yml",
	"contents": {
		"on": {"pull_request": null},
		"env": {"NIX_CONFIG": valid_nix_config},
		"jobs": {
			"plan": {
				"timeout-minutes": 15,
				"steps": [
					valid_step("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"),
					path_check_step,
					nix_install_step("steps.paths.outputs.run == 'true'"),
					eval_cache_step,
					cachix_step(true),
				],
			},
			"build": {
				"needs": "plan",
				"if": "needs.plan.outputs.has-builds == 'true'",
				"timeout-minutes": 60,
				"steps": [
					valid_step("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"),
					valid_step("./.github/actions/local"),
					valid_step("DeterminateSystems/nix-installer-action@3138316df39ed29be04236d7ffc686fa525866aa"),
					eval_cache_step,
					cachix_step(true),
				],
			},
		},
	},
}]

cluster_workflows := [{
	"path": ".github/workflows/build-nix.yml",
	"contents": {
		"on": {"pull_request": null},
		"env": {"NIX_CONFIG": valid_nix_config},
		"jobs": {
			"plan": {
				"timeout-minutes": 15,
				"outputs": {
					"alpha": "${{ steps.plan.outputs.alpha }}",
					"beta": "${{ steps.plan.outputs.beta }}",
					"devshell": "${{ steps.plan.outputs.devshell }}",
				},
				"steps": [
					valid_step("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"),
					path_check_step,
					nix_install_step("steps.paths.outputs.eval == 'true'"),
					eval_cache_step,
					{"run": "nix run --no-update-lock-file --inputs-from . dvnpkgs#dvn-ci-plan -- all"},
				],
			},
			"build-linux": {
				"needs": "plan",
				"if": "needs.plan.outputs.alpha == 'true'",
				"runs-on": "ubuntu-latest",
				"timeout-minutes": 60,
				"steps": [
					valid_step("DeterminateSystems/nix-installer-action@3138316df39ed29be04236d7ffc686fa525866aa"),
					eval_cache_step,
					cachix_step(true),
					{"run": "nix build .#nixosConfigurations.alpha.config.system.build.toplevel"},
				],
			},
			"build-darwin": {
				"needs": "plan",
				"if": "needs.plan.outputs.beta == 'true'",
				"runs-on": "macos-latest",
				"timeout-minutes": 60,
				"steps": [
					valid_step("DeterminateSystems/nix-installer-action@3138316df39ed29be04236d7ffc686fa525866aa"),
					eval_cache_step,
					cachix_step(true),
					{"run": "nix build .#darwinConfigurations.beta.config.system.build.toplevel"},
				],
			},
		},
	},
}]

test_valid_base_workflows_pass if {
	count(deny) == 0 with input as base_workflows
}

test_valid_cluster_workflows_pass if {
	count(deny) == 0 with input as cluster_workflows with data.ci as {"nixos": ["alpha"], "darwin": ["beta"]}
}

test_missing_cluster_build_target_denied if {
	msgs := deny with input as cluster_workflows with data.ci as {"nixos": ["alpha", "gamma"], "darwin": ["beta"]}
	".github/workflows/build-nix.yml: nixos build targets missing {\"gamma\"}, extra set()" in msgs
	".github/workflows/build-nix.yml: plan outputs missing {\"gamma\"}, extra set()" in msgs
}

test_cachix_without_continue_on_error_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"jobs": {"build": {
				"timeout-minutes": 30,
				"steps": [cachix_step(false)],
			}},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job build cachix-action step must set continue-on-error: true"}
}

test_unpinned_action_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"jobs": {"build": {
				"timeout-minutes": 30,
				"steps": [valid_step("actions/checkout@v4")],
			}},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job build action actions/checkout@v4 must pin a 40-char commit SHA"}
}

test_unpinned_reusable_workflow_denied if {
	bad := [{
		"path": ".github/workflows/update.yml",
		"contents": {
			"jobs": {"update": {"uses": "org/repo/.github/workflows/update.yml@main"}},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/update.yml: job update reusable workflow org/repo/.github/workflows/update.yml@main must pin a 40-char commit SHA"}
}

test_missing_timeout_minutes_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"jobs": {"build": {"steps": [valid_step("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1")]}},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job build must set a positive timeout-minutes"}
}

test_pr_nix_without_path_gate_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"on": {"pull_request": null},
			"env": {"NIX_CONFIG": valid_nix_config},
			"jobs": {"plan": {
				"timeout-minutes": 15,
				"steps": [
					valid_step("DeterminateSystems/nix-installer-action@3138316df39ed29be04236d7ffc686fa525866aa"),
					eval_cache_step,
				],
			}},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job plan installs Nix on pull_request without a path gate"}
}

test_eval_cache_without_workflow_namespace_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"on": {"pull_request": null},
			"env": {"NIX_CONFIG": valid_nix_config},
			"jobs": {"plan": {
				"timeout-minutes": 15,
				"steps": [
					path_check_step,
					nix_install_step("steps.paths.outputs.run == 'true'"),
					{
						"uses": "actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9",
						"with": {
							"path": "~/.cache/nix/eval-cache-v*",
							"key": "nix-eval-v1-${{ runner.os }}-${{ hashFiles('flake.lock') }}",
						},
					},
				],
			}},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job plan eval-cache key must include github.workflow to avoid cross-workflow cache races"}
}

test_nix_job_without_eval_cache_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"on": {"pull_request": null},
			"env": {"NIX_CONFIG": valid_nix_config},
			"jobs": {"plan": {
				"timeout-minutes": 15,
				"steps": [
					path_check_step,
					nix_install_step("steps.paths.outputs.run == 'true'"),
				],
			}},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job plan installs Nix and must cache ~/.cache/nix/eval-cache-v*"}
}

test_nix_workflow_without_nix_config_tuning_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"on": {"pull_request": null},
			"env": {"NIX_CONFIG": "accept-flake-config = true\n"},
			"jobs": {"plan": {
				"timeout-minutes": 15,
				"steps": [
					path_check_step,
					nix_install_step("steps.paths.outputs.run == 'true'"),
					eval_cache_step,
				],
			}},
		},
	}]
	msgs := deny with input as bad
	msgs == {
		".github/workflows/ci.yml: workflow env.NIX_CONFIG must set allow-import-from-derivation",
		".github/workflows/ci.yml: workflow env.NIX_CONFIG must set connect-timeout",
		".github/workflows/ci.yml: workflow env.NIX_CONFIG must set download-buffer-size",
		".github/workflows/ci.yml: workflow env.NIX_CONFIG must set fallback",
	}
}

test_shared_setup_nix_and_ci_paths_pass if {
	ok := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"on": {"pull_request": null},
			"env": {"NIX_CONFIG": valid_nix_config},
			"jobs": {"plan": {
				"timeout-minutes": 15,
				"steps": [
					valid_step("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"),
					valid_step("devon-systems/.github/actions/ci-paths@de50e91b14b9298d76f2ec0b9113d0ab5703801a"),
					{
						"if": "steps.paths.outputs.run == 'true'",
						"uses": "devon-systems/.github/actions/setup-nix@de50e91b14b9298d76f2ec0b9113d0ab5703801a",
					},
				],
			}},
		},
	}]
	count(deny) == 0 with input as ok
}

test_shared_setup_nix_without_path_gate_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"on": {"pull_request": null},
			"env": {"NIX_CONFIG": valid_nix_config},
			"jobs": {"plan": {
				"timeout-minutes": 15,
				"steps": [
					valid_step("devon-systems/.github/actions/setup-nix@de50e91b14b9298d76f2ec0b9113d0ab5703801a"),
				],
			}},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job plan installs Nix on pull_request without a path gate"}
}
