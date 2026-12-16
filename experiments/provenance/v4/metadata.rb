# Derive surface inputs only. No bundled JavaScript or workflow is executed.
require 'psych'
require 'json'
require 'digest'

def mapping(node)
  return {} unless node.is_a?(Psych::Nodes::Mapping)
  node.children.each_slice(2).map { |k,v| [k.value, v] }.to_h
end

metadata = JSON.parse(File.read(ARGV.fetch(0))).sort.to_h.map do |ref, sha|
  name, version = ref.split('@')
  org, repo, sub = name.split('/')
  raise unless org == 'actions' && sha.match?(/\A[0-9a-f]{40}\z/)
  path = File.join(ARGV.fetch(1),repo,sha,sub.to_s,'action.yml')
  body = File.read(path)
  doc = mapping(Psych.parse(body).root)
  inputs = mapping(doc['inputs'])
  cache = {}
  %w[cache package-manager-cache cache-jdk].each do |key|
    next unless inputs.key?(key)
    cache[key] = mapping(inputs[key])['default']&.value
  end
  [ref,{revision: sha, sha256: Digest::SHA256.hexdigest(body), inputs: inputs.keys.sort, cache: cache, post: mapping(doc['runs']).key?('post')}]
end
puts JSON.pretty_generate(metadata.to_h)
