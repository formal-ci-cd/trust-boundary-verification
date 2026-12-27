# Convert only the frozen inert fixture bytes to data. No expression execution.
require 'json'
require 'yaml'

def parse(text)
  d = YAML.safe_load(text)
  # Psych may resolve 'on' as a Boolean under YAML 1.1.
  d['on'] = d.delete(true) if d.key?(true) && !d.key?('on')
  d
end

puts JSON.generate(JSON.parse(STDIN.read).map { |pair| pair.map { |s| parse(s) } })
