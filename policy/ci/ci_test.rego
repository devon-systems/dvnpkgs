package main

valid_step(uses) := {"uses": uses}

cachix_step(continue_on_error) := {
	"uses": "cachix/cachix-action@982fc1dcbd6f7b2fc2fffb14df5755bd482f4a1d",
	"continue-on-error": continue_on_error,
}

base_workflows := [
	{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"jobs": {
				"build": {"steps": [
					valid_step("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"),
					valid_step("./.github/actions/local"),
					cachix_step(true),
				]},
			},
		},
	},
	{
		"path": ".github/workflows/update-zen.yml",
		"contents": {
			"jobs": {
				"update-zen": {"uses": "./.github/workflows/update-package.yml"},
			},
		},
	},
]

test_valid_workflows_pass if {
	count(deny) == 0 with input as base_workflows
}

test_cachix_without_continue_on_error_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"jobs": {
				"build": {"steps": [cachix_step(false)]},
			},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job build cachix-action step must set continue-on-error: true"}
}

test_cachix_missing_continue_on_error_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"jobs": {
				"build": {"steps": [valid_step("cachix/cachix-action@982fc1dcbd6f7b2fc2fffb14df5755bd482f4a1d")]},
			},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job build cachix-action step must set continue-on-error: true"}
}

test_unpinned_action_denied if {
	bad := [{
		"path": ".github/workflows/ci.yml",
		"contents": {
			"jobs": {
				"build": {"steps": [valid_step("actions/checkout@v4")]},
			},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/ci.yml: job build action actions/checkout@v4 must pin a 40-char commit SHA"}
}

test_unpinned_reusable_workflow_denied if {
	bad := [{
		"path": ".github/workflows/update-zen.yml",
		"contents": {
			"jobs": {
				"update-zen": {"uses": "org/repo/.github/workflows/update.yml@main"},
			},
		},
	}]
	msgs := deny with input as bad
	msgs == {".github/workflows/update-zen.yml: job update-zen reusable workflow org/repo/.github/workflows/update.yml@main must pin a 40-char commit SHA"}
}
