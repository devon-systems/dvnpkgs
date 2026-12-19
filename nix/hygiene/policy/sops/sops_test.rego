package main

flux_data := {
	"active_hosts": ["alpha"],
	"flux_recipient": "age1flux",
	"host_recipients": ["age1aly", "age1root"],
	"key_files": ["aly_laptop.pub", "flux_k8s.pub", "root_alpha.pub"],
}

strict_flux_data := object.union(flux_data, {
	"key_files": ["aly_alpha.pub", "flux_k8s.pub", "root_alpha.pub"],
	"strict_aly_keys": true,
})

infra_data := {
	"key_files": ["aly_laptop.pub"],
	"recipients": ["age1aly"],
}

flux_input := [
	{
		"path": ".sops.yaml",
		"contents": {"creation_rules": [
			{"path_regex": "^k8s/secrets/.*\\.ya?ml$", "key_groups": [{"age": ["age1aly", "age1root", "age1flux"]}]},
			{"path_regex": "^secrets/.*\\.ya?ml$", "key_groups": [{"age": ["age1aly", "age1root"]}]},
		]},
	},
	{"path": "secrets/host.yaml", "contents": {"sops": {"age": [{"recipient": "age1aly"}, {"recipient": "age1root"}]}}},
	{"path": "k8s/secrets/app.yaml", "contents": {"sops": {"age": [{"recipient": "age1aly"}, {"recipient": "age1root"}, {"recipient": "age1flux"}]}}},
]

infra_input := [
	{
		"path": ".sops.yaml",
		"contents": {"creation_rules": [
			{"path_regex": "^secrets/.*\\.ya?ml$", "key_groups": [{"age": ["age1aly"]}]},
		]},
	},
	{"path": "secrets/tf.yaml", "contents": {"sops": {"age": [{"recipient": "age1aly"}]}}},
]

test_valid_flux_repo_passes if {
	count(deny) == 0 with input as flux_input with data.sops as flux_data
}

test_valid_strict_flux_repo_passes if {
	count(deny) == 0 with input as flux_input with data.sops as strict_flux_data
}

test_strict_flux_rejects_non_active_aly_key if {
	bad := object.union(strict_flux_data, {"key_files": ["aly_retired.pub", "flux_k8s.pub", "root_alpha.pub"]})
	msgs := deny with input as flux_input with data.sops as bad
	msgs == {"keys/aly_retired.pub: unexpected or retired key file"}
}

test_valid_infra_repo_passes if {
	count(deny) == 0 with input as infra_input with data.sops as infra_data
}

test_missing_encrypted_recipient_denied if {
	bad := [
		flux_input[0],
		{"path": "secrets/host.yaml", "contents": {"sops": {"age": [{"recipient": "age1aly"}]}}},
	]
	msgs := deny with input as bad with data.sops as flux_data
	msgs == {"secrets/host.yaml: encrypted file missing {\"age1root\"}, extra set()"}
}
