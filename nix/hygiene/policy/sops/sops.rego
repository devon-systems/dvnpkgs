package main

sops_config := file.contents if {
	some file in input
	file.path == ".sops.yaml"
}

rules := object.get(sops_config, "creation_rules", [])

secret_files contains file if {
	some file in input
	not file.path in {".sops.yaml", "k8s/secrets/kustomization.yaml", "k8s/secrets/kustomization.yml"}
}

is_flux_mode if {
	object.get(data.sops, "flux_recipient", null) != null
}

allowed_key_file(name) if {
	not is_flux_mode
	regex.match(`^aly_[a-z0-9-]+\.pub$`, name)
}

allowed_key_file(name) if {
	is_flux_mode
	name == "flux_k8s.pub"
}

allowed_key_file(name) if {
	is_flux_mode
	some host in data.sops.active_hosts
	name == sprintf("root_%s.pub", [host])
}

allowed_key_file(name) if {
	is_flux_mode
	object.get(data.sops, "strict_aly_keys", false) == true
	some host in data.sops.active_hosts
	name == sprintf("aly_%s.pub", [host])
}

allowed_key_file(name) if {
	is_flux_mode
	object.get(data.sops, "strict_aly_keys", false) != true
	regex.match(`^aly_[a-z0-9-]+\.pub$`, name)
}

expected(path) := {r | some r in data.sops.host_recipients} | {data.sops.flux_recipient} if {
	is_flux_mode
	startswith(path, "k8s/secrets/")
} else := {r | some r in data.sops.host_recipients} if {
	is_flux_mode
} else := {r | some r in data.sops.recipients}

first_rule(path) := rules[min(indices)] if {
	indices := {i | some i, rule in rules; regex.match(object.get(rule, "path_regex", ""), path)}
	count(indices) > 0
}

deny contains msg if {
	not is_flux_mode
	count(object.get(data.sops, "recipients", [])) == 0
	msg := "keys/: at least one aly_<host>.pub recipient key is required"
}

deny contains msg if {
	some name in data.sops.key_files
	not allowed_key_file(name)
	msg := sprintf("keys/%s: unexpected or retired key file", [name])
}

deny contains msg if {
	some file in secret_files
	not first_rule(file.path)
	msg := sprintf("%s: no matching .sops.yaml creation_rule", [file.path])
}

deny contains msg if {
	some file in secret_files
	rule := first_rule(file.path)
	actual := {r |
		groups := object.get(rule, "key_groups", [])
		count(groups) == 1
		some r in groups[0].age
	}
	wanted := expected(file.path)
	actual != wanted
	msg := sprintf("%s: creation rule missing %v, extra %v", [file.path, wanted - actual, actual - wanted])
}

deny contains msg if {
	some file in secret_files
	actual := {key.recipient | some key in file.contents.sops.age}
	wanted := expected(file.path)
	actual != wanted
	msg := sprintf("%s: encrypted file missing %v, extra %v", [file.path, wanted - actual, actual - wanted])
}
